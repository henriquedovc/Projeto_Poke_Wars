"""
Primeiros testes automáticos do motor de batalha.

Como rodar (com o venv ativado, na pasta do projeto):
    python manage.py test battles

Quase todos os testes usam SimpleTestCase, que não mexe no banco de dados.
Só o último grupo (CombatantFromDatabaseTests) usa TestCase: o Django cria
um banco de teste temporário, separado do pokemon_war, e apaga no final.
"""
from django.test import SimpleTestCase, TestCase

from pokedex.models import EspecieMovimento, EspeciePokemon, Move

from .battle import STRUGGLE, choose_best_move, run_turn, simulate_battle, turn_order
from .combatant import BattleMove, Combatant, combatant_from_species
from .models import Battle
from .damage import check_hit, use_move
from .stats import calculate_hp, calculate_stat
from .type_chart import get_stab, get_type_multiplier


class FakeRng:
    """
    Substitui o módulo random nos testes, para o resultado ser sempre o mesmo.
    - randint  -> usado pela precisão (check_hit)
    - random   -> usado pelo sorteio de crítico (menor que 1/24 = crítico)
    - uniform  -> usado pela variação aleatória de dano (0.85 a 1.0)
    """

    def __init__(self, randint_value=1, random_value=0.5, uniform_value=1.0):
        self.randint_value = randint_value
        self.random_value = random_value
        self.uniform_value = uniform_value

    def randint(self, a, b):
        return self.randint_value

    def random(self):
        return self.random_value

    def uniform(self, a, b):
        return self.uniform_value

    def choice(self, options):
        # usado pela IA quando só tem golpes de status: pega sempre o primeiro
        return options[0]


def make_combatant(types, attack=100, defense=100, sp_attack=100,
                   sp_defense=100, level=50, hp=200, speed=100, moves=None,
                   name='teste'):
    return Combatant(
        name=name, level=level, types=types,
        max_hp=hp, current_hp=hp,
        attack=attack, defense=defense,
        sp_attack=sp_attack, sp_defense=sp_defense, speed=speed,
        moves=moves or [],
    )


def make_move(type='normal', category='fisico', power=80, accuracy=100,
              priority=0, name='golpe-teste'):
    return BattleMove(name=name, type=type, category=category,
                      power=power, accuracy=accuracy, priority=priority)


class TypeChartTests(SimpleTestCase):

    def test_super_efetivo(self):
        self.assertEqual(get_type_multiplier('water', ['fire', None]), 2)

    def test_pouco_efetivo(self):
        self.assertEqual(get_type_multiplier('fire', ['water', None]), 0.5)

    def test_neutro(self):
        self.assertEqual(get_type_multiplier('normal', ['fire', None]), 1)

    def test_imunidade(self):
        self.assertEqual(get_type_multiplier('normal', ['ghost', None]), 0)
        self.assertEqual(get_type_multiplier('electric', ['ground', None]), 0)

    def test_dois_tipos_multiplicam(self):
        # Gelo contra Dragão/Voador (Dragonite) = 2 x 2 = 4x
        self.assertEqual(get_type_multiplier('ice', ['dragon', 'flying']), 4)
        # Grama contra Água/Terra (Swampert) = 2 x 2 = 4x
        self.assertEqual(get_type_multiplier('grass', ['water', 'ground']), 4)
        # Fogo contra Grama/Água seria 2 x 0.5 = 1x
        self.assertEqual(get_type_multiplier('fire', ['grass', 'water']), 1)

    def test_imunidade_vence_fraqueza(self):
        # Elétrico contra Água/Terra (Quagsire) = 2 x 0 = 0
        self.assertEqual(get_type_multiplier('electric', ['water', 'ground']), 0)

    def test_stab(self):
        self.assertEqual(get_stab('fire', ['fire', 'flying']), 1.5)
        self.assertEqual(get_stab('water', ['fire', 'flying']), 1.0)


class StatsTests(SimpleTestCase):
    # Valores conferidos com a fórmula oficial (sem EVs e natureza neutra).

    def test_hp_pikachu_nivel_50(self):
        # Pikachu: HP base 35, IV 31, nível 50 -> 110
        self.assertEqual(calculate_hp(35, 31, 50), 110)

    def test_hp_nivel_100(self):
        self.assertEqual(calculate_hp(35, 31, 100), 211)

    def test_stat_pikachu_nivel_50(self):
        # Pikachu: Ataque base 55, IV 31, nível 50 -> 75
        self.assertEqual(calculate_stat(55, 31, 50), 75)

    def test_stat_nivel_1(self):
        # No nível 1 os status ficam quase iguais para todo mundo
        self.assertEqual(calculate_stat(55, 0, 1), 6)
        self.assertEqual(calculate_hp(35, 0, 1), 11)


class DamageTests(SimpleTestCase):
    # Com nível 50, ataque 100, defesa 100 e poder 80, o dano base é 37:
    # ((2*50//5 + 2) * 80 * 100 // 100) // 50 + 2 = 37

    def test_dano_neutro_sem_stab(self):
        attacker = make_combatant(['fire'])
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender, make_move('normal'), rng=FakeRng())
        self.assertTrue(resultado['hit'])
        self.assertEqual(resultado['damage'], 37)
        self.assertEqual(defender.current_hp, 200 - 37)

    def test_stab_aumenta_dano(self):
        attacker = make_combatant(['normal'])
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender, make_move('normal'), rng=FakeRng())
        self.assertEqual(resultado['damage'], 55)  # floor(37 * 1.5)

    def test_super_efetivo_dobra_dano(self):
        attacker = make_combatant(['normal'])
        defender = make_combatant(['fire'])
        resultado = use_move(attacker, defender, make_move('water'), rng=FakeRng())
        self.assertEqual(resultado['effectiveness'], 2)
        self.assertEqual(resultado['damage'], 74)

    def test_critico(self):
        attacker = make_combatant(['fire'])
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender, make_move('normal'),
                             rng=FakeRng(random_value=0.0))
        self.assertTrue(resultado['critical'])
        self.assertEqual(resultado['damage'], 55)  # floor(37 * 1.5)

    def test_variacao_minima(self):
        attacker = make_combatant(['fire'])
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender, make_move('normal'),
                             rng=FakeRng(uniform_value=0.85))
        self.assertEqual(resultado['damage'], 31)  # floor(37 * 0.85)

    def test_imunidade_nao_causa_dano(self):
        attacker = make_combatant(['normal'])
        defender = make_combatant(['ghost'])
        resultado = use_move(attacker, defender, make_move('normal'), rng=FakeRng())
        self.assertTrue(resultado['hit'])
        self.assertEqual(resultado['damage'], 0)
        self.assertEqual(defender.current_hp, 200)

    def test_golpe_especial_usa_status_especiais(self):
        # Ataque físico fraco, ataque especial forte: o golpe especial deve usar sp_attack
        attacker = make_combatant(['fire'], attack=10, sp_attack=100)
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender,
                             make_move('normal', category='especial'), rng=FakeRng())
        self.assertEqual(resultado['damage'], 37)

    def test_golpe_fisico_usa_status_fisicos(self):
        attacker = make_combatant(['fire'], attack=100, sp_attack=10)
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender, make_move('normal'), rng=FakeRng())
        self.assertEqual(resultado['damage'], 37)

    def test_golpe_de_status_nao_causa_dano(self):
        attacker = make_combatant(['normal'])
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender,
                             make_move(category='status', power=None), rng=FakeRng())
        self.assertTrue(resultado['hit'])
        self.assertEqual(resultado['damage'], 0)

    def test_errou_o_golpe(self):
        attacker = make_combatant(['normal'])
        defender = make_combatant(['normal'])
        resultado = use_move(attacker, defender, make_move(accuracy=70),
                             rng=FakeRng(randint_value=71))
        self.assertFalse(resultado['hit'])
        self.assertEqual(defender.current_hp, 200)

    def test_hp_nao_fica_negativo(self):
        attacker = make_combatant(['normal'], attack=500, level=100)
        defender = make_combatant(['normal'], defense=10, hp=20)
        use_move(attacker, defender, make_move(power=150), rng=FakeRng())
        self.assertEqual(defender.current_hp, 0)
        self.assertTrue(defender.is_fainted)

    def test_check_hit_golpe_que_nunca_erra(self):
        self.assertTrue(check_hit(make_move(accuracy=None), rng=FakeRng(randint_value=100)))


class TurnOrderTests(SimpleTestCase):

    def test_mais_rapido_ataca_primeiro(self):
        lento = make_combatant(['normal'], speed=50, name='lento')
        rapido = make_combatant(['normal'], speed=120, name='rapido')
        ordem = turn_order(lento, make_move(), rapido, make_move(), rng=FakeRng())
        self.assertEqual(ordem[0][0].name, 'rapido')

    def test_prioridade_vence_velocidade(self):
        # Quick Attack (prioridade +1) age antes mesmo sendo mais lento
        lento = make_combatant(['normal'], speed=50, name='lento')
        rapido = make_combatant(['normal'], speed=120, name='rapido')
        ordem = turn_order(lento, make_move(priority=1), rapido, make_move(), rng=FakeRng())
        self.assertEqual(ordem[0][0].name, 'lento')

    def test_empate_de_velocidade_e_sorteado(self):
        a = make_combatant(['normal'], name='a')
        b = make_combatant(['normal'], name='b')
        primeiro = turn_order(a, make_move(), b, make_move(), rng=FakeRng(random_value=0.1))
        self.assertEqual(primeiro[0][0].name, 'a')
        primeiro = turn_order(a, make_move(), b, make_move(), rng=FakeRng(random_value=0.9))
        self.assertEqual(primeiro[0][0].name, 'b')


class ChooseBestMoveTests(SimpleTestCase):

    def test_prefere_golpe_super_efetivo(self):
        normal = make_move('normal', power=90, name='normal')
        agua = make_move('water', power=60, name='agua')
        atacante = make_combatant(['fire'], moves=[normal, agua])
        alvo = make_combatant(['fire'])
        # normal: 90 x 1 = 90 / agua: 60 x 2 = 120
        self.assertEqual(choose_best_move(atacante, alvo).name, 'agua')

    def test_evita_golpe_sem_efeito(self):
        normal = make_move('normal', power=120, name='normal')
        sombra = make_move('ghost', power=40, name='sombra')
        atacante = make_combatant(['fire'], moves=[normal, sombra])
        alvo = make_combatant(['ghost'])
        self.assertEqual(choose_best_move(atacante, alvo).name, 'sombra')

    def test_considera_stab(self):
        normal = make_move('normal', power=90, name='normal')
        fogo = make_move('fire', power=70, name='fogo')
        atacante = make_combatant(['fire'], moves=[normal, fogo])
        alvo = make_combatant(['normal'])
        # fogo: 70 x 1.5 = 105 / normal: 90
        self.assertEqual(choose_best_move(atacante, alvo).name, 'fogo')

    def test_sem_golpes_usa_struggle(self):
        atacante = make_combatant(['normal'])
        self.assertIs(choose_best_move(atacante, make_combatant(['normal'])), STRUGGLE)

    def test_so_golpes_de_status_escolhe_um_deles(self):
        growl = make_move(category='status', power=None, name='growl')
        atacante = make_combatant(['normal'], moves=[growl])
        escolhido = choose_best_move(atacante, make_combatant(['normal']), rng=FakeRng())
        self.assertEqual(escolhido.name, 'growl')


class RunTurnTests(SimpleTestCase):

    def test_os_dois_atacam(self):
        jogador = make_combatant(['fire'], speed=120, name='jogador')
        selvagem = make_combatant(['fire'], speed=50, name='selvagem')
        eventos = run_turn(jogador, make_move(), selvagem, make_move(), rng=FakeRng())
        self.assertEqual([e['attacker'] for e in eventos], ['jogador', 'selvagem'])
        self.assertEqual(jogador.current_hp, 200 - 37)
        self.assertEqual(selvagem.current_hp, 200 - 37)

    def test_quem_desmaia_nao_ataca(self):
        jogador = make_combatant(['fire'], speed=120, name='jogador')
        selvagem = make_combatant(['fire'], speed=50, hp=30, name='selvagem')
        eventos = run_turn(jogador, make_move(), selvagem, make_move(), rng=FakeRng())
        self.assertEqual(len(eventos), 1)
        self.assertTrue(eventos[0]['target_fainted'])
        self.assertEqual(jogador.current_hp, 200)


class SimulateBattleTests(SimpleTestCase):

    def test_mais_forte_vence(self):
        jogador = make_combatant(['water'], speed=120, name='jogador',
                                 moves=[make_move('water')])
        selvagem = make_combatant(['fire'], speed=50, name='selvagem',
                                  moves=[make_move('fire')])
        resultado = simulate_battle(jogador, selvagem, rng=FakeRng())
        self.assertEqual(resultado['winner'], 'player')
        self.assertTrue(selvagem.is_fainted)
        # Água com STAB e 2x: floor(37 * 1.5 * 2) = 111 -> 2 golpes derrubam 200 de HP
        self.assertEqual(resultado['turns'], 2)

    def test_empate_por_limite_de_turnos(self):
        growl = make_move(category='status', power=None, name='growl')
        jogador = make_combatant(['normal'], moves=[growl])
        selvagem = make_combatant(['normal'], moves=[growl])
        resultado = simulate_battle(jogador, selvagem, rng=FakeRng(), max_turns=5)
        self.assertIsNone(resultado['winner'])
        self.assertEqual(resultado['turns'], 5)


class CombatantFromDatabaseTests(TestCase):
    """Usa o banco de teste: confere se combatant.py monta a ficha certa a partir dos models."""

    def setUp(self):
        self.pikachu = EspeciePokemon.objects.create(
            pokeapi_id=25, nome='pikachu', tipo_primario='electric',
            hp_base=35, ataque_base=55, defesa_base=40,
            ataque_especial_base=50, defesa_especial_base=50, velocidade_base=90,
        )
        golpes = [
            # nome, tipo, categoria, poder, precisão, prioridade, nível em que aprende
            ('thunder-shock', 'electric', 'especial', 40, 100, 0, 1),
            ('quick-attack', 'normal', 'fisico', 40, 100, 1, 5),
            ('growl', 'normal', 'status', None, 100, 0, 1),
            ('thunderbolt', 'electric', 'especial', 90, 100, 0, 30),
        ]
        for i, (nome, tipo, cat, poder, prec, prio, nivel) in enumerate(golpes, start=1):
            move = Move.objects.create(pokeapi_id=i, nome=nome, tipo=tipo, categoria=cat,
                                       poder=poder, precisao=prec, prioridade=prio)
            EspecieMovimento.objects.create(especie=self.pikachu, movimento=move,
                                            nivel_aprendizado=nivel)

    def test_status_do_selvagem_com_iv_padrao(self):
        c = combatant_from_species(self.pikachu, 50)
        self.assertEqual(c.types, ['electric', None])
        self.assertEqual(c.max_hp, calculate_hp(35, 15, 50))
        self.assertEqual(c.current_hp, c.max_hp)
        self.assertEqual(c.speed, calculate_stat(90, 15, 50))

    def test_golpes_respeitam_o_nivel(self):
        nomes_nv10 = {m.name for m in combatant_from_species(self.pikachu, 10).moves}
        self.assertEqual(nomes_nv10, {'thunder-shock', 'quick-attack', 'growl'})
        nomes_nv30 = {m.name for m in combatant_from_species(self.pikachu, 30).moves}
        self.assertIn('thunderbolt', nomes_nv30)

    def test_categoria_em_portugues_chega_na_batalha(self):
        categorias = {m.name: m.category for m in combatant_from_species(self.pikachu, 30).moves}
        self.assertEqual(categorias['thunderbolt'], 'especial')
        self.assertEqual(categorias['quick-attack'], 'fisico')

    def test_batalha_entre_dois_pokemons_do_banco(self):
        jogador = combatant_from_species(self.pikachu, 30)
        selvagem = combatant_from_species(self.pikachu, 5)
        resultado = simulate_battle(jogador, selvagem, rng=FakeRng())
        self.assertEqual(resultado['winner'], 'player')


class BattleServiceTests(TestCase):
    """Batalha salva no banco: criar, escolher golpe, resolver turnos, terminar."""

    def setUp(self):
        from django.contrib.auth.models import User
        from pokedex.models import PokemonCapturado

        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.outro = User.objects.create_user('gary', password='x').perfiljogador

        self.squirtle = EspeciePokemon.objects.create(
            pokeapi_id=7, nome='squirtle', tipo_primario='water',
            hp_base=44, ataque_base=48, defesa_base=65,
            ataque_especial_base=50, defesa_especial_base=64, velocidade_base=43,
        )
        self.charmander = EspeciePokemon.objects.create(
            pokeapi_id=4, nome='charmander', tipo_primario='fire',
            hp_base=39, ataque_base=52, defesa_base=43,
            ataque_especial_base=60, defesa_especial_base=50, velocidade_base=65,
        )
        self.water_gun = Move.objects.create(pokeapi_id=55, nome='water-gun', tipo='water',
                                             categoria='especial', poder=40, precisao=100)
        self.tackle = Move.objects.create(pokeapi_id=33, nome='tackle', tipo='normal',
                                          categoria='fisico', poder=40, precisao=100)
        self.ember = Move.objects.create(pokeapi_id=52, nome='ember', tipo='fire',
                                         categoria='especial', poder=40, precisao=100)
        EspecieMovimento.objects.create(especie=self.charmander, movimento=self.ember,
                                        nivel_aprendizado=1)

        self.meu_squirtle = PokemonCapturado.objects.create(
            jogador=self.perfil, especie=self.squirtle, nivel=30,
            iv_hp=31, iv_ataque=31, iv_defesa=31, iv_ataque_especial=31,
            iv_defesa_especial=31, iv_velocidade=31,
        )
        self.meu_squirtle.movimentos_atuais.set([self.water_gun, self.tackle])

    def _start(self, level=5):
        from .services import start_wild_battle
        return start_wild_battle(self.perfil, self.meu_squirtle, self.charmander, level)

    def test_criar_batalha(self):
        battle = self._start()
        self.assertEqual(battle.status, 'active')
        lados = {p.side: p for p in battle.participants.all()}
        self.assertEqual(lados[1].player, self.perfil)
        self.assertTrue(lados[2].is_ai)
        self.assertEqual(lados[1].current_hp, calculate_hp(44, 31, 30))
        self.assertEqual(lados[2].current_hp, calculate_hp(39, 15, 5))

    def test_nao_pode_ter_duas_batalhas_ativas(self):
        from .services import BattleError
        self._start()
        with self.assertRaises(BattleError):
            self._start()

    def test_nao_pode_usar_pokemon_de_outro_jogador(self):
        from .services import BattleError, start_wild_battle
        with self.assertRaises(BattleError):
            start_wild_battle(self.outro, self.meu_squirtle, self.charmander, 5)

    def test_turno_salva_hp_e_historico(self):
        from .services import choose_move
        battle = self._start(level=30)
        acoes = choose_move(battle, self.perfil, self.water_gun, rng=FakeRng())
        self.assertEqual(len(acoes), 2)
        battle.refresh_from_db()
        self.assertEqual(battle.turn, 2)
        selvagem = battle.participants.get(side=2)
        self.assertEqual(selvagem.current_hp, acoes[0].target_hp_after
                         if acoes[0].attacker.side == 1 else acoes[1].target_hp_after)
        self.assertEqual(battle.actions.count(), 2)
        self.assertIsNone(selvagem.chosen_move)   # escolha é limpa depois do turno

    def test_golpe_que_o_pokemon_nao_conhece(self):
        from .services import BattleError, choose_move
        battle = self._start()
        with self.assertRaises(BattleError):
            choose_move(battle, self.perfil, self.ember, rng=FakeRng())

    def test_batalha_ate_o_fim(self):
        from .services import BattleError, choose_move
        battle = self._start(level=5)   # Squirtle nv.30 contra Charmander nv.5
        for _ in range(20):
            choose_move(battle, self.perfil, self.water_gun, rng=FakeRng())
            battle.refresh_from_db()
            if battle.status != 'active':
                break
        self.assertEqual(battle.status, 'finished')
        self.assertEqual(battle.winner_side, 1)
        with self.assertRaises(BattleError):
            choose_move(battle, self.perfil, self.water_gun, rng=FakeRng())

    def test_fugir(self):
        from .services import flee
        battle = self._start()
        flee(battle, self.perfil)
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'fled')


class BattleViewTests(BattleServiceTests):
    """Tela de batalha pelo navegador (reaproveita o setUp dos testes de serviço)."""

    # Os testes herdados de BattleServiceTests não precisam rodar de novo aqui
    test_criar_batalha = test_nao_pode_ter_duas_batalhas_ativas = None
    test_nao_pode_usar_pokemon_de_outro_jogador = test_turno_salva_hp_e_historico = None
    test_golpe_que_o_pokemon_nao_conhece = test_batalha_ate_o_fim = test_fugir = None

    def setUp(self):
        super().setUp()
        self.client.login(username='ash', password='x')

    def test_comecar_batalha_pelo_detalhe(self):
        from django.urls import reverse
        resposta = self.client.post(reverse('start_wild_battle', args=[self.meu_squirtle.pk]))
        battle = Battle.objects.get()
        self.assertRedirects(resposta, reverse('battle_detail', args=[battle.pk]))
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'water gun')
        self.assertContains(pagina, 'selvagem apareceu')

    def test_usar_golpe_pela_tela(self):
        from django.urls import reverse
        battle = self._start(level=30)
        resposta = self.client.post(reverse('battle_choose_move', args=[battle.pk]),
                                    {'move': self.water_gun.pk}, follow=True)
        self.assertContains(resposta, 'usou water gun')
        battle.refresh_from_db()
        self.assertEqual(battle.turn, 2)

    def test_outro_jogador_nao_ve_minha_batalha(self):
        from django.urls import reverse
        battle = self._start()
        self.client.logout()
        self.client.login(username='gary', password='x')
        resposta = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertEqual(resposta.status_code, 404)

    def test_fugir_pela_tela(self):
        from django.urls import reverse
        battle = self._start()
        self.client.post(reverse('battle_flee', args=[battle.pk]))
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'fled')

    def test_menu_batalha_leva_para_batalha_ativa(self):
        from django.urls import reverse
        battle = self._start()
        resposta = self.client.get(reverse('battle_home'))
        self.assertRedirects(resposta, reverse('battle_detail', args=[battle.pk]))

    def test_so_o_cry_do_inimigo_vai_para_a_tela(self):
        from django.urls import reverse
        self.charmander.cry_url = 'https://exemplo.com/cries/4.ogg'   # inimigo
        self.charmander.save()
        self.squirtle.cry_url = 'https://exemplo.com/cries/7.ogg'     # meu
        self.squirtle.save()
        battle = self._start()
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'data-cry-url="https://exemplo.com/cries/4.ogg"')
        self.assertNotContains(pagina, 'cries/7.ogg')
        self.assertContains(pagina, 'data-battle-intro="true"')

    def test_sem_cry_nao_quebra(self):
        from django.urls import reverse
        battle = self._start()
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'data-cry-url=""')


class ExperienceRulesTests(SimpleTestCase):

    def test_curva_de_nivel(self):
        from .experience import level_for_xp, xp_for_level
        self.assertEqual(xp_for_level(10), 1000)
        self.assertEqual(level_for_xp(999), 9)
        self.assertEqual(level_for_xp(1000), 10)
        self.assertEqual(level_for_xp(10 ** 9), 100)   # nunca passa do 100

    def test_xp_da_batalha(self):
        from types import SimpleNamespace
        from .experience import battle_xp
        bulbasaur = SimpleNamespace(experiencia_base=64)
        self.assertEqual(battle_xp(bulbasaur, 7), 64)            # 64 x 7 / 7
        self.assertEqual(battle_xp(bulbasaur, 7, won=False), 21)  # perdeu: 1/3

    def test_estimativa_sem_xp_base(self):
        from types import SimpleNamespace
        from .experience import base_experience
        especie = SimpleNamespace(experiencia_base=None, hp_base=45, ataque_base=49, defesa_base=49,
                                  ataque_especial_base=65, defesa_especial_base=65, velocidade_base=45)
        self.assertEqual(base_experience(especie), 64)   # 318 / 5 = 63,6 -> 64


class ExperienceBattleTests(BattleServiceTests):
    """XP no fim da batalha (reaproveita o setUp: Squirtle nv.30 do jogador)."""

    test_criar_batalha = test_nao_pode_ter_duas_batalhas_ativas = None
    test_nao_pode_usar_pokemon_de_outro_jogador = test_turno_salva_hp_e_historico = None
    test_golpe_que_o_pokemon_nao_conhece = test_batalha_ate_o_fim = test_fugir = None

    def _win(self, battle):
        from .services import choose_move
        for _ in range(20):
            choose_move(battle, self.perfil, self.water_gun, rng=FakeRng())
            battle.refresh_from_db()
            if battle.status != 'active':
                return battle

    def test_vencer_da_xp_e_salva_no_participante(self):
        from .experience import xp_for_level
        self.charmander.experiencia_base = 62
        self.charmander.save()
        battle = self._win(self._start(level=5))
        self.assertEqual(battle.winner_side, 1)
        meu = battle.participants.get(side=1)
        self.assertEqual(meu.xp_gained, 62 * 5 // 7)
        self.meu_squirtle.refresh_from_db()
        self.assertEqual(self.meu_squirtle.experiencia, xp_for_level(30) + 44)
        self.assertEqual(self.meu_squirtle.nivel, 30)

    def test_sobe_de_nivel_e_aprende_golpe(self):
        from .experience import xp_for_level
        # Squirtle quase no nível 31 e um golpe novo esperando nesse nível
        self.meu_squirtle.experiencia = xp_for_level(31) - 1
        self.meu_squirtle.save()
        bubble = Move.objects.create(pokeapi_id=145, nome='bubble', tipo='water',
                                     categoria='especial', poder=40, precisao=100)
        EspecieMovimento.objects.create(especie=self.squirtle, movimento=bubble, nivel_aprendizado=31)
        EspecieMovimento.objects.create(especie=self.squirtle, movimento=self.water_gun, nivel_aprendizado=10)
        battle = self._win(self._start(level=5))
        self.meu_squirtle.refresh_from_db()
        self.assertEqual(self.meu_squirtle.nivel, 31)
        self.assertIn(bubble, self.meu_squirtle.movimentos_atuais.all())
        meu = battle.participants.get(side=1)
        self.assertEqual((meu.level_before, meu.level_after), (30, 31))

    def test_tela_mostra_xp_e_nivel(self):
        from django.urls import reverse
        from .experience import xp_for_level
        self.meu_squirtle.experiencia = xp_for_level(31) - 1
        self.meu_squirtle.save()
        EspecieMovimento.objects.create(especie=self.squirtle, movimento=self.water_gun, nivel_aprendizado=10)
        battle = self._win(self._start(level=5))
        self.client.login(username='ash', password='x')
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'de XP!')
        self.assertContains(pagina, 'Subiu para o nível 31!')

    def test_fugir_nao_da_xp(self):
        from .services import flee
        battle = self._start()
        flee(battle, self.perfil)
        self.meu_squirtle.refresh_from_db()
        self.assertEqual(self.meu_squirtle.experiencia, 0)
