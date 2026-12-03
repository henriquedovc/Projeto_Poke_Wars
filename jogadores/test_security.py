"""
Testes de segurança (auditoria de 2026-12-03): números inválidos não dão erro 500, limites de
pedidos, CSP, cliques duplos que não podem duplicar moedas/batalhas e a limpeza de capturas.

Como rodar:  python manage.py test jogadores
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from battles.services import BattleError, start_wild_battle
from core.security import parse_int
from jogadores.views import ACCOUNTS_PER_IP
from pokedex.models import EspeciePokemon, PokemonCapturado
from pokedex.team import TeamError, add_to_team, heal_cost, heal_now
from shop.models import Item


class ParseIntTests(TestCase):
    def test_numeros_validos_e_invalidos(self):
        self.assertEqual(parse_int('12'), 12)
        self.assertEqual(parse_int(' 7 '), 7)
        self.assertIsNone(parse_int('²'))            # passa no isdigit(), quebraria o int()
        self.assertIsNone(parse_int('9' * 30))       # estouraria o inteiro do PostgreSQL
        self.assertIsNone(parse_int('-1'))
        self.assertIsNone(parse_int(None))
        self.assertEqual(parse_int('abc', default=0), 0)


class SecurityBase(TestCase):
    def setUp(self):
        cache.clear()   # os limites de pedidos ficam no cache e duram entre os testes
        self.user = User.objects.create_user('ash', password='senha-forte-123')
        self.perfil = self.user.perfiljogador
        self.perfil.inicial_escolhido = True
        self.perfil.save(update_fields=['inicial_escolhido'])
        self.especie = EspeciePokemon.objects.create(
            pokeapi_id=19, nome='rattata', tipo_primario='normal', hp_base=30, ataque_base=56,
            defesa_base=35, ataque_especial_base=25, defesa_especial_base=35, velocidade_base=72,
        )
        self.client.force_login(self.user)

    def novo(self, nivel=5):
        return PokemonCapturado.objects.create(jogador=self.perfil, especie=self.especie, nivel=nivel)


class BadInputTests(SecurityBase):
    """Formulário adulterado (pelo DevTools, por exemplo) nunca derruba o site."""

    def test_loja_com_quantidade_gigante(self):
        item = Item.objects.filter(kind=Item.KIND_POKEBALL).first()
        moedas = self.perfil.moedas
        response = self.client.post(reverse('shop_buy', args=[item.pk]), {'quantidade': '9' * 30})
        self.assertEqual(response.status_code, 302)
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, moedas)

    def test_busca_da_pokedex_com_numero_gigante(self):
        response = self.client.get(reverse('pokedex_list'), {'q': '#' + '9' * 30})
        self.assertEqual(response.status_code, 200)

    def test_filtro_de_nivel_estranho(self):
        response = self.client.get(reverse('my_pokemons'), {'nivel_min': '²', 'nivel_max': '9' * 30})
        self.assertEqual(response.status_code, 200)

    def test_curar_pokemon_com_id_gigante(self):
        response = self.client.post(reverse('pokemon_center_heal'), {'pokemon': '9' * 30})
        self.assertEqual(response.status_code, 302)

    def test_inicial_com_id_estranho(self):
        self.perfil.inicial_escolhido = False
        self.perfil.save(update_fields=['inicial_escolhido'])
        response = self.client.post(reverse('choose_starter'), {'especie': '²'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(PokemonCapturado.objects.filter(jogador=self.perfil).exists())


class RaceConditionTests(SecurityBase):
    def test_nao_abre_duas_batalhas(self):
        a = self.novo()
        add_to_team(a)
        start_wild_battle(self.perfil, a, self.especie, 3)
        with self.assertRaises(BattleError):
            start_wild_battle(self.perfil, a, self.especie, 3)

    def test_curar_duas_vezes_so_cobra_uma(self):
        a = self.novo()
        a.desmaiado_ate = timezone.now() + timedelta(minutes=5)
        a.save()
        moedas = self.perfil.moedas
        heal_now(self.perfil, [a])
        # segundo clique com o objeto antigo (ainda "desmaiado" na memória da outra aba)
        velho = PokemonCapturado.objects.get(pk=a.pk)
        velho.desmaiado_ate = timezone.now() + timedelta(minutes=5)
        with self.assertRaises(TeamError):
            heal_now(self.perfil, [velho])
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, moedas - heal_cost(a))


class CaptureCleanupTests(SecurityBase):
    def test_limpeza_nao_apaga_quem_esta_batalhando(self):
        lutando, sobra = self.novo(), self.novo()
        add_to_team(lutando)
        add_to_team(sobra)
        start_wild_battle(self.perfil, lutando, self.especie, 3)
        self.client.post(reverse('delete_filtered_captures'), {'raridade_especie': 'comum'})
        self.assertTrue(PokemonCapturado.objects.filter(pk=lutando.pk).exists())
        self.assertFalse(PokemonCapturado.objects.filter(pk=sobra.pk).exists())

    def test_limpeza_reorganiza_a_equipe(self):
        a, b = self.novo(), self.novo()
        add_to_team(a)
        add_to_team(b)
        a.especie = EspeciePokemon.objects.create(
            pokeapi_id=150, nome='mewtwo', tipo_primario='psychic', hp_base=106, ataque_base=110,
            defesa_base=90, ataque_especial_base=154, defesa_especial_base=90, velocidade_base=130,
            raridade='lendario')
        a.save()
        self.client.post(reverse('delete_filtered_captures'), {'raridade_especie': 'lendario'})
        b.refresh_from_db()
        self.assertEqual(b.posicao_equipe, 1)


class RateLimitTests(SecurityBase):
    def test_login_bloqueia_depois_de_muitas_tentativas(self):
        self.client.logout()
        codes = [self.client.post(reverse('login'), {'username': 'ash', 'password': 'errada'}).status_code
                 for _ in range(11)]
        self.assertEqual(codes[:10], [200] * 10)
        self.assertEqual(codes[10], 429)

    def test_cadastro_limita_contas_por_ip(self):
        self.client.logout()
        for i in range(ACCOUNTS_PER_IP):
            self.client.post(reverse('register'), {'username': f'novo{i}', 'password1': 'Senha-forte-123',
                                                   'password2': 'Senha-forte-123'})
            self.client.logout()
        self.client.post(reverse('register'), {'username': 'mais1', 'password1': 'Senha-forte-123',
                                               'password2': 'Senha-forte-123'})
        self.assertFalse(User.objects.filter(username='mais1').exists())
        self.assertEqual(User.objects.filter(username__startswith='novo').count(), ACCOUNTS_PER_IP)


class HeadersTests(SecurityBase):
    def test_csp_com_nonce_nos_scripts(self):
        response = self.client.get(reverse('home'))
        policy = response.headers.get('Content-Security-Policy', '')
        self.assertIn("script-src 'self' 'nonce-", policy)
        nonce = policy.split("'nonce-")[1].split("'")[0]
        self.assertContains(response, f'<script nonce="{nonce}">')
        self.assertEqual(response.headers.get('X-Frame-Options'), 'DENY')
