"""
Golpes de dano que a PokeAPI deixa SEM poder fixo (poder = null) ou cujo poder muda na batalha.

Dois tipos:
- fixed_damage(): golpes que causam um dano exato, sem a fórmula normal
  (ex.: Seismic Toss tira HP igual ao nível de quem usa).
- variable_power(): golpes cujo PODER depende da situação (HP, velocidade, peso...).
  Depois de calcular o poder, o dano segue a fórmula normal.

Regras oficiais (geração 9). O jogo não tem amizade nem itens segurados, então:
- Return e Frustration: poder 70 (dependem da amizade).
- Fling e Natural Gift falham (dependem de item) — ver move_data.ITEM_MOVES_FAIL.
- Peso: vem de EspeciePokemon.peso (comando popular_peso). Sem o peso importado (0),
  Low Kick, Grass Knot, Heavy Slam e Heat Crash usam poder 60.
"""
import random

FAIL = 'fail'

OHKO_MOVES = {'fissure', 'guillotine', 'horn-drill', 'sheer-cold'}
ALWAYS_FAIL = {'spit-up', 'natural-gift', 'fling'}   # spit-up só falha sem Stockpile (ver abaixo)
FIXED_DAMAGE_MOVES = {
    'seismic-toss', 'night-shade', 'dragon-rage', 'sonic-boom', 'psywave', 'super-fang',
    'natures-madness', 'ruination', 'endeavor', 'final-gambit', 'counter', 'mirror-coat',
    'metal-burst', 'comeuppance', 'bide',
} | OHKO_MOVES | {'natural-gift', 'fling'}
VARIABLE_POWER_MOVES = {
    'flail', 'reversal', 'crush-grip', 'wring-out', 'hard-press', 'electro-ball', 'gyro-ball',
    'low-kick', 'grass-knot', 'heat-crash', 'heavy-slam', 'return', 'frustration', 'magnitude',
    'present', 'punishment', 'trump-card', 'beat-up', 'stored-power', 'power-trip', 'spit-up',
    'fury-cutter', 'echoed-voice', 'rollout', 'ice-ball', 'rage-fist', 'last-respects',
    'eruption', 'water-spout', 'dragon-energy', 'triple-kick', 'triple-axel',
}
# Golpes com poder normal na PokeAPI, mas que mudam com a situação (ver damage._power_modifier)


def is_special_damage_move(move):
    """True para os golpes de dano tratados neste arquivo."""
    return move.name in FIXED_DAMAGE_MOVES or move.name in VARIABLE_POWER_MOVES


def fixed_damage(attacker, defender, move, rng=random):
    """
    Dano exato do golpe, FAIL se o golpe falha, ou None se o golpe usa a fórmula normal.
    (Bide é tratado em damage.py, porque leva 3 turnos.)
    """
    name = move.name
    if name in ('natural-gift', 'fling'):
        return FAIL
    if name in ('seismic-toss', 'night-shade'):
        return attacker.level
    if name == 'dragon-rage':
        return 40
    if name == 'sonic-boom':
        return 20
    if name == 'psywave':
        return max(1, attacker.level * rng.randint(50, 150) // 100)
    if name in ('super-fang', 'natures-madness', 'ruination'):
        return max(1, defender.current_hp // 2)
    if name == 'endeavor':
        diff = defender.current_hp - attacker.current_hp
        return diff if diff > 0 else FAIL
    if name == 'final-gambit':
        damage = attacker.current_hp
        attacker.current_hp = 0   # quem usa desmaia
        return damage
    if name in OHKO_MOVES:
        if defender.level > attacker.level:
            return FAIL
        return defender.current_hp   # nocaute em um golpe
    if name == 'counter':
        return 2 * damage_taken_by(attacker, 'fisico') or FAIL
    if name == 'mirror-coat':
        return 2 * damage_taken_by(attacker, 'especial') or FAIL
    if name in ('metal-burst', 'comeuppance'):
        return attacker.damage_taken * 3 // 2 if attacker.hit_by_foe and attacker.damage_taken else FAIL
    return None


def damage_taken_by(user, category):
    """Dano que `user` recebeu do oponente neste turno, se foi da categoria certa (0 se não)."""
    if not user.hit_by_foe:
        return 0
    return user.damage_taken if user.damage_taken_category == category else 0


def weight_power_low_kick(target_weight):
    """Low Kick / Grass Knot: quanto mais pesado o ALVO, mais forte."""
    for limit, power in ((10, 20), (25, 40), (50, 60), (100, 80), (200, 100)):
        if target_weight < limit:
            return power
    return 120


def weight_power_heavy_slam(user_weight, target_weight):
    """Heavy Slam / Heat Crash: quanto mais pesado QUEM USA em relação ao alvo, mais forte."""
    ratio = user_weight / max(0.1, target_weight)
    for limit, power in ((5, 120), (4, 100), (3, 80), (2, 60)):
        if ratio >= limit:
            return power
    return 40


def positive_boosts(combatant):
    return sum(stage for stage in combatant.stages.values() if stage > 0)


def variable_power(attacker, defender, move, rng=random, pp_left=None):
    """Poder do golpe na situação atual, ou None se não for um golpe de poder variável."""
    name = move.name
    volatile = attacker.volatile
    if name in ('flail', 'reversal'):
        p = 48 * attacker.current_hp // max(1, attacker.max_hp)
        for limit, power in ((1, 200), (4, 150), (9, 100), (16, 80), (32, 40)):
            if p <= limit:
                return power
        return 20
    if name in ('crush-grip', 'wring-out'):
        return max(1, 120 * defender.current_hp // max(1, defender.max_hp))
    if name == 'hard-press':
        return max(1, 100 * defender.current_hp // max(1, defender.max_hp))
    if name in ('eruption', 'water-spout', 'dragon-energy'):
        return max(1, 150 * attacker.current_hp // max(1, attacker.max_hp))
    if name == 'electro-ball':
        ratio = attacker.speed / max(1, defender.speed)
        for limit, power in ((4, 150), (3, 120), (2, 80), (1, 60)):
            if ratio >= limit:
                return power
        return 40
    if name == 'gyro-ball':
        return min(150, 25 * defender.speed // max(1, attacker.speed) + 1)
    if name in ('low-kick', 'grass-knot'):
        return weight_power_low_kick(defender.weight) if defender.weight else 60
    if name in ('heat-crash', 'heavy-slam'):
        if attacker.weight and defender.weight:
            return weight_power_heavy_slam(attacker.weight, defender.weight)
        return 60
    if name in ('return', 'frustration'):
        return 70
    if name == 'magnitude':
        roll = rng.randint(1, 100)
        for limit, power in ((5, 10), (15, 30), (35, 50), (65, 70), (85, 90), (95, 110)):
            if roll <= limit:
                return power
        return 150
    if name == 'present':
        return attacker.turn_flags.get('present_power', 40)
    if name == 'punishment':
        return min(200, 60 + 20 * positive_boosts(defender))
    if name in ('stored-power', 'power-trip'):
        return 20 + 20 * positive_boosts(attacker)
    if name == 'trump-card':
        return {0: 200, 1: 80, 2: 60, 3: 50}.get(pp_left, 40)
    if name == 'beat-up':
        return attacker.turn_flags.get('beat_up_power', 5 + attacker.base_attack // 10)
    if name == 'spit-up':
        return 100 * volatile.get('stockpile', 0)
    if name == 'fury-cutter':
        streak = _streak(attacker, name)
        return min(160, 40 * 2 ** streak)
    if name == 'echoed-voice':
        streak = _streak(attacker, name)
        return min(200, 40 * (streak + 1))
    if name in ('rollout', 'ice-ball'):
        count = (volatile.get('locked') or {}).get('count', 0)
        return 30 * 2 ** count * (2 if volatile.get('defense_curl') else 1)
    if name == 'rage-fist':
        return min(350, 50 + 50 * volatile.get('hits_taken', 0))
    if name == 'last-respects':
        return 50 + 50 * attacker.fainted_allies
    if name in ('triple-kick', 'triple-axel'):
        step = 10 if name == 'triple-kick' else 20
        return step * attacker.turn_flags.get('hit_number', 1)
    return None


def _streak(attacker, name):
    """Quantas vezes seguidas (antes desta) o golpe acertou (Fury Cutter, Echoed Voice)."""
    streak = attacker.volatile.get('streak') or {}
    return streak.get('count', 0) if streak.get('name') == name else 0


def estimated_power(move):
    """Poder aproximado, só para a IA comparar golpes (não precisa ser exato)."""
    if move.power and move.power > 1:
        return move.power
    if move.name in OHKO_MOVES or move.name in ALWAYS_FAIL or move.name == 'bide':
        return 0
    return 60
