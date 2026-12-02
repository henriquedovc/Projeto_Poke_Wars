"""
Testes da captura com pokébola na batalha selvagem (fase 3).

Como rodar:  python manage.py test battles
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from pokedex.models import EspecieMovimento, EspeciePokemon, Move, PokemonCapturado
from shop.economy import give_item, item_quantity
from shop.models import Item

from .capture import MIN_CHANCE, catch_chance, chance_label
from .models import Battle
from .services import BattleError, choose_move, start_wild_battle, throw_ball
from .tests import IV_KEYS_TESTE, FakeRng


class FakeBall:
    def __init__(self, bonus='1', guaranteed=False):
        self.catch_bonus = Decimal(bonus) if bonus else None
        self.guaranteed_catch = guaranteed


class CatchChanceTests(SimpleTestCase):
    def test_hp_cheio_e_hp_baixo(self):
        # capture_rate 255, bola comum: HP cheio = 1/3; 1 HP de 100 = quase 1
        self.assertAlmostEqual(catch_chance(255, FakeBall(), 100, 100), 1 / 3)
        self.assertAlmostEqual(catch_chance(255, FakeBall(), 1, 100), 1 - 2 / 300)

    def test_bonus_da_bola_e_limite_de_100(self):
        self.assertAlmostEqual(catch_chance(45, FakeBall('2'), 50, 100), 45 / 255 * 2 * (2 / 3))
        self.assertEqual(catch_chance(255, FakeBall('4'), 1, 100), 1.0)

    def test_minimo_de_1_por_cento(self):
        self.assertEqual(catch_chance(3, FakeBall(), 100, 100), MIN_CHANCE)

    def test_mitica_e_garantida(self):
        self.assertEqual(catch_chance(3, FakeBall(None, guaranteed=True), 100, 100), 1.0)

    def test_texto_da_chance(self):
        self.assertEqual(chance_label(1 / 3), '33%')
        self.assertEqual(chance_label(0.01), '1%')
        self.assertEqual(chance_label(0.055), '5,5%')


class ThrowBallTests(TestCase):
    """Squirtle nv.30 do jogador contra um Charmander selvagem (capture_rate 45)."""

    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.perfil.inicial_escolhido = True
        self.perfil.save(update_fields=['inicial_escolhido'])
        self.squirtle = EspeciePokemon.objects.create(
            pokeapi_id=7, nome='squirtle', tipo_primario='water', hp_base=44, ataque_base=48,
            defesa_base=65, ataque_especial_base=50, defesa_especial_base=64, velocidade_base=43,
        )
        self.charmander = EspeciePokemon.objects.create(
            pokeapi_id=4, nome='charmander', tipo_primario='fire', hp_base=39, ataque_base=52,
            defesa_base=43, ataque_especial_base=60, defesa_especial_base=50, velocidade_base=65,
            capture_rate=45, cry_url='https://exemplo.com/4.ogg',
        )
        self.tackle = Move.objects.create(pokeapi_id=33, nome='tackle', tipo='normal',
                                          categoria='fisico', poder=40, precisao=100)
        self.ember = Move.objects.create(pokeapi_id=52, nome='ember', tipo='fire',
                                         categoria='especial', poder=40, precisao=100)
        EspecieMovimento.objects.create(especie=self.charmander, movimento=self.ember, nivel_aprendizado=1)
        self.meu = PokemonCapturado.objects.create(
            jogador=self.perfil, especie=self.squirtle, nivel=30, experiencia=30 ** 3,
            iv_hp=31, iv_ataque=31, iv_defesa=31, iv_ataque_especial=31,
            iv_defesa_especial=31, iv_velocidade=31,
        )
        self.meu.movimentos_atuais.set([self.tackle])
        self.comum = Item.objects.get(kind='pokebola', rarity='comum')     # o kit inicial já tem 10
        self.mitica = Item.objects.get(kind='pokebola', rarity='mitico')
        self.ivs = {key: 20 for key in IV_KEYS_TESTE}
        self.ivs['iv_velocidade'] = 31

    def _start(self, level=10):
        return start_wild_battle(self.perfil, self.meu, self.charmander, level, wild_ivs=self.ivs)

    def test_selvagem_ganha_ivs_sorteados(self):
        battle = start_wild_battle(self.perfil, self.meu, self.charmander, 10)
        ivs = battle.participants.get(side=2).ivs
        self.assertEqual(set(ivs), set(IV_KEYS_TESTE))
        self.assertTrue(all(0 <= valor <= 31 for valor in ivs.values()))

    def test_captura_cria_pokemon_com_os_ivs_do_selvagem(self):
        battle = self._start(level=10)
        acoes = throw_ball(battle, self.perfil, self.comum, rng=FakeRng(random_value=0.0))
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'captured')
        capturado = battle.caught_pokemon
        self.assertEqual(capturado.jogador, self.perfil)
        self.assertEqual((capturado.especie, capturado.nivel), (self.charmander, 10))
        self.assertEqual(capturado.iv_velocidade, 31)
        self.assertEqual(capturado.iv_hp, 20)
        self.assertIn(self.ember, capturado.movimentos_atuais.all())
        self.assertEqual(item_quantity(self.perfil, self.comum), 9)   # gastou 1
        self.assertEqual(len(acoes), 1)
        self.assertTrue(acoes[0].hit)
        # capturar dá XP, mas não moedas
        meu = battle.participants.get(side=1)
        self.assertGreater(meu.xp_gained, 0)
        self.assertEqual(meu.coins_gained, 0)

    def test_escapou_perde_a_vez_e_o_selvagem_ataca(self):
        battle = self._start(level=10)
        acoes = throw_ball(battle, self.perfil, self.comum, rng=FakeRng(random_value=0.99))
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'active')
        self.assertEqual(battle.turn, 2)
        self.assertFalse(acoes[0].hit)
        self.assertEqual([a.kind for a in acoes], ['capture', 'move'])
        self.assertEqual(acoes[1].attacker.side, 2)   # só o selvagem atacou
        self.assertEqual(acoes[1].order, 2)
        self.assertEqual(PokemonCapturado.objects.filter(jogador=self.perfil).count(), 1)
        # pode tentar de novo
        throw_ball(battle, self.perfil, self.comum, rng=FakeRng(random_value=0.0))
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'captured')

    def test_mitica_captura_sempre(self):
        give_item(self.perfil, self.mitica, 1)
        self.charmander.capture_rate = 3
        self.charmander.save()
        battle = self._start()
        throw_ball(battle, self.perfil, self.mitica, rng=FakeRng(random_value=0.999))
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'captured')
        self.assertEqual(item_quantity(self.perfil, self.mitica), 0)

    def test_sem_a_pokebola_nao_joga(self):
        battle = self._start()
        with self.assertRaises(BattleError):
            throw_ball(battle, self.perfil, self.mitica, rng=FakeRng(random_value=0.0))
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'active')
        self.assertFalse(battle.actions.exists())

    def test_nao_joga_em_batalha_encerrada(self):
        battle = self._start()
        throw_ball(battle, self.perfil, self.comum, rng=FakeRng(random_value=0.0))
        with self.assertRaises(BattleError):
            throw_ball(battle, self.perfil, self.comum, rng=FakeRng(random_value=0.0))
        with self.assertRaises(BattleError):
            choose_move(battle, self.perfil, self.tackle, rng=FakeRng())
        self.assertEqual(item_quantity(self.perfil, self.comum), 9)

    def test_selvagem_pode_derrotar_quem_tenta_capturar(self):
        self.meu.nivel = 2
        self.meu.save()
        battle = self._start(level=60)
        for _ in range(10):
            throw_ball(battle, self.perfil, self.comum, rng=FakeRng(random_value=0.99))
            battle.refresh_from_db()
            if battle.status != 'active':
                break
        self.assertEqual((battle.status, battle.winner_side), ('finished', 2))


class CaptureViewTests(ThrowBallTests):
    """Tela da batalha: lista de pokébolas, jogar pela tela e resultado."""

    test_selvagem_ganha_ivs_sorteados = test_captura_cria_pokemon_com_os_ivs_do_selvagem = None
    test_escapou_perde_a_vez_e_o_selvagem_ataca = test_mitica_captura_sempre = None
    test_sem_a_pokebola_nao_joga = test_nao_joga_em_batalha_encerrada = None
    test_selvagem_pode_derrotar_quem_tenta_capturar = None

    def setUp(self):
        super().setUp()
        self.client.login(username='ash', password='x')

    def test_tela_mostra_pokebolas_e_chance(self):
        battle = self._start()
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'Pokébola Comum')
        self.assertContains(pagina, 'Chance 5,9%')   # 45/255 × 1 × 1/3
        self.assertContains(pagina, 'você tem 10')
        self.assertContains(pagina, 'IV Raro')    # IVs 20 e 31 → média 21,8/31 = 70%

    def test_sem_pokebolas_aponta_para_a_loja(self):
        from shop.models import InventoryItem
        InventoryItem.objects.filter(player=self.perfil).delete()
        battle = self._start()
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'Você está sem pokébolas.')

    def test_jogar_mitica_pela_tela(self):
        give_item(self.perfil, self.mitica, 1)
        battle = self._start()
        resposta = self.client.post(reverse('battle_throw_ball', args=[battle.pk]),
                                    {'item': self.mitica.pk}, follow=True)
        self.assertContains(resposta, 'Você jogou uma Pokébola Mítica!')
        self.assertContains(resposta, 'Você capturou charmander!')
        self.assertContains(resposta, 'is-caught')
        self.assertContains(resposta, 'https://exemplo.com/4.ogg')   # grito na animação
        battle.refresh_from_db()
        self.assertContains(resposta, reverse('pokemon_detail', args=[battle.caught_pokemon.pk]))

    def test_item_que_nao_e_pokebola_da_404(self):
        lure = Item.objects.get(kind='pokelure', rarity='comum')
        battle = self._start()
        resposta = self.client.post(reverse('battle_throw_ball', args=[battle.pk]), {'item': lure.pk})
        self.assertEqual(resposta.status_code, 404)
