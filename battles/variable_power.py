"""
Golpes de dano que a PokeAPI deixa SEM poder fixo (poder = null).

Dois tipos:
- fixed_damage(): golpes que causam um dano exato, sem a fórmula normal
  (ex.: Seismic Toss tira HP igual ao nível de quem usa).
- variable_power(): golpes cujo PODER depende da situação (HP, velocidade...).
  Depois de calcular o poder, o dano segue a fórmula normal.

Simplificações (o jogo ainda não tem peso, amizade, itens nem "stockpile"):
- Low Kick, Grass Knot, Heat Crash, Heavy Slam: poder 60 (dependem do peso).
- Return e Frustration: poder 70 (dependem da amizade).
- Spit Up, Natural Gift e Fling: falham (dependem de itens/Stockpile).
- Bide: devolve o dobro do dano recebido no turno (no jogo oficial leva 2 turnos).
"""
import random

FAIL = 'fail'

OHKO_MOVES = {'fissure', 'guillotine', 'horn-drill', 'sheer-cold'}
ALWAYS_FAIL = {'spit-up', 'natural-gift', 'fling'}
FIXED_DAMAGE_MOVES = {
    'seismic-toss', 'night-shade', 'dragon-rage', 'sonic-boom', 'psywave', 'super-fang',
    'natures-madness', 'endeavor', 'final-gambit', 'counter', 'mirror-coat', 'metal-burst', 'bide',
} | OHKO_MOVES | ALWAYS_FAIL
VARIABLE_POWER_MOVES = {
    'flail', 'reversal', 'crush-grip', 'wring-out', 'electro-ball', 'gyro-ball', 'low-kick',
    'grass-knot', 'heat-crash', 'heavy-slam', 'return', 'frustration', 'magnitude', 'present',
    'punishment', 'trump-card', 'beat-up',
}


def is_special_damage_move(move):
    """True para os golpes de dano tratados neste arquivo."""
    return move.name in FIXED_DAMAGE_MOVES or move.name in VARIABLE_POWER_MOVES


def fixed_damage(attacker, defender, move, rng=random):
    """
    Dano exato do golpe, FAIL se o golpe falha, ou None se o golpe usa a fórmula normal.
    """
    name = move.name
    if name in ALWAYS_FAIL:
        return FAIL
    if name in ('seismic-toss', 'night-shade'):
        return attacker.level
    if name == 'dragon-rage':
        return 40
    if name == 'sonic-boom':
        return 20
    if name == 'psywave':
        return max(1, attacker.level * rng.randint(50, 150) // 100)
    if name in ('super-fang', 'natures-madness'):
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
    if name == 'metal-burst':
        return attacker.damage_taken * 3 // 2 or FAIL
    if name == 'bide':
        return 2 * attacker.damage_taken or FAIL
    return None


def damage_taken_by(user, category):
    """Dano que `user` recebeu neste turno, se foi da categoria certa (0 se não)."""
    return user.damage_taken if user.damage_taken_category == category else 0


def variable_power(attacker, defender, move, rng=random, pp_left=None):
    """Poder do golpe na situação atual, ou None se não for um golpe de poder variável."""
    name = move.name
    if name in ('flail', 'reversal'):
        p = 48 * attacker.current_hp // max(1, attacker.max_hp)
        for limit, power in ((1, 200), (4, 150), (9, 100), (16, 80), (32, 40)):
            if p <= limit:
                return power
        return 20
    if name in ('crush-grip', 'wring-out'):
        return max(1, 120 * defender.current_hp // max(1, defender.max_hp))
    if name == 'electro-ball':
        ratio = attacker.speed / max(1, defender.speed)
        for limit, power in ((4, 150), (3, 120), (2, 80), (1, 60)):
            if ratio >= limit:
                return power
        return 40
    if name == 'gyro-ball':
        return min(150, 25 * defender.speed // max(1, attacker.speed) + 1)
    if name in ('low-kick', 'grass-knot', 'heat-crash', 'heavy-slam'):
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
        return rng.choice((40, 40, 40, 40, 80, 80, 80, 120))
    if name == 'punishment':
        boosts = sum(stage for stage in defender.stages.values() if stage > 0)
        return min(200, 60 + 20 * boosts)
    if name == 'trump-card':
        return {0: 200, 1: 80, 2: 60, 3: 50}.get(pp_left, 40)
    if name == 'beat-up':
        return 30
    return None


def estimated_power(move):
    """Poder aproximado, só para a IA comparar golpes (não precisa ser exato)."""
    if move.power:
        return move.power
    if move.name in OHKO_MOVES or move.name in ALWAYS_FAIL:
        return 0
    return 60
