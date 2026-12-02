"""
Primeiros testes automáticos do motor de batalha.

Como rodar (com o venv ativado, na pasta do projeto):
    python manage.py test battles

Todos os testes aqui usam SimpleTestCase, que não mexe no banco de dados.
As funções testadas (type_chart, stats, damage) são cálculo puro.
"""
from django.test import SimpleTestCase

from .combatant import BattleMove, Combatant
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


def make_combatant(types, attack=100, defense=100, sp_attack=100,
                   sp_defense=100, level=50, hp=200):
    return Combatant(
        name='teste', level=level, types=types,
        max_hp=hp, current_hp=hp,
        attack=attack, defense=defense,
        sp_attack=sp_attack, sp_defense=sp_defense, speed=100,
    )


def make_move(type='normal', category='fisico', power=80, accuracy=100):
    return BattleMove(name='golpe-teste', type=type, category=category,
                      power=power, accuracy=accuracy)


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
