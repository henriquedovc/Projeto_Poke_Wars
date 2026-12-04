"""
Testes das cartas colecionáveis (Pokédex / Meus Pokémon), da ficha com abas e dos filtros de tipo.

Como rodar:  python manage.py test pokedex
"""
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import EspeciePokemon, Evolucao, Move, PokemonCapturado
from .templatetags.pokemon_ui import nome_golpe, tipo_claro, tipo_cor, tipo_pt
from .views import _dados_da_carta


class TipoFiltrosTests(SimpleTestCase):
    def test_nome_em_portugues(self):
        self.assertEqual(tipo_pt('fire'), 'Fogo')
        self.assertEqual(tipo_pt('Water'), 'Água')
        self.assertEqual(tipo_pt('shadow'), 'Shadow')   # desconhecido: só capitaliza

    def test_cor_so_da_tabela(self):
        self.assertEqual(tipo_cor('fire'), '#ee8130')
        self.assertEqual(tipo_cor('"><script>'), '#a8a77a')   # nada vindo de fora vai para o style=""
        self.assertEqual(tipo_cor(None), '#a8a77a')

    def test_tipos_claros_e_nome_do_golpe(self):
        self.assertTrue(tipo_claro('electric'))
        self.assertFalse(tipo_claro('fire'))
        self.assertEqual(nome_golpe('fire-spin'), 'fire spin')


def _especie(pokeapi_id, nome, tipo='fire', raridade='raro'):
    return EspeciePokemon.objects.create(
        pokeapi_id=pokeapi_id, nome=nome, tipo_primario=tipo, raridade=raridade,
        hp_base=58, ataque_base=64, defesa_base=58,
        ataque_especial_base=80, defesa_especial_base=65, velocidade_base=80,
        sprite_url=f'https://exemplo.com/{pokeapi_id}.png',
    )


class CartasEFichaTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ash', password='x')
        perfil = self.user.perfiljogador
        perfil.inicial_escolhido = True
        perfil.save(update_fields=['inicial_escolhido'])
        self.charmander = _especie(4, 'charmander')
        self.charmeleon = _especie(5, 'charmeleon')
        self.charizard = _especie(6, 'charizard')
        Evolucao.objects.create(especie_origem=self.charmander, especie_destino=self.charmeleon,
                                gatilho='level-up', nivel_minimo=16)
        Evolucao.objects.create(especie_origem=self.charmeleon, especie_destino=self.charizard,
                                gatilho='level-up', nivel_minimo=36)
        self.captura = PokemonCapturado.objects.create(
            jogador=perfil, especie=self.charmeleon, nivel=24, experiencia=24 ** 3, posicao_equipe=1,
            iv_hp=31, iv_ataque=12, iv_defesa=25, iv_ataque_especial=28, iv_defesa_especial=9, iv_velocidade=30,
        )
        golpe = Move.objects.create(pokeapi_id=83, nome='fire-spin', tipo='fire', categoria='especial',
                                    poder=35, precisao=85, pp=15)
        self.captura.movimentos_atuais.set([golpe])
        self.client.login(username='ash', password='x')

    def test_dados_da_carta(self):
        ivs = {'a': 31, 'b': 12, 'c': 25, 'd': 28, 'e': 9, 'f': 30}
        carta = _dados_da_carta(self.captura, ivs)
        # mesma conta da ficha: HP 69, ataque/defesa 38, velocidade 50 no nível 24
        self.assertEqual((carta['hp'], carta['ataque'], carta['defesa'], carta['velocidade']), (69, 38, 38, 50))
        self.assertEqual(carta['estrelas'], '★★★★')   # média 22,5 / 31

    def test_meus_pokemon_mostra_carta(self):
        pagina = self.client.get(reverse('my_pokemons'))
        self.assertContains(pagina, 'tcg-card tcg-card--raro')
        self.assertContains(pagina, 'HP 69')
        self.assertContains(pagina, 'EQUIPE #1')
        self.assertContains(pagina, '>Fogo</span>')
        self.assertContains(pagina, reverse('pokemon_detail', args=[self.captura.pk]))

    def test_pokedex_mostra_total_base(self):
        pagina = self.client.get(reverse('pokedex_list'))
        self.assertContains(pagina, '405 TOTAL')

    def test_ficha_tem_abas_golpes_e_cadeia(self):
        pagina = self.client.get(reverse('pokemon_detail', args=[self.captura.pk]))
        self.assertContains(pagina, 'id="aba-golpes"')
        self.assertContains(pagina, 'fire spin')
        self.assertContains(pagina, 'PREC. 85%')
        # cadeia: anterior (charmander), atual e próxima (charizard, faltam 12 níveis)
        self.assertContains(pagina, 'forma anterior')
        self.assertContains(pagina, 'VOCÊ ESTÁ AQUI')
        self.assertContains(pagina, 'faltam 12 níveis')
