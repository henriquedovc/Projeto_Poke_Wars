"""
O que acontece quando um pokemon usa um golpe.

- check_hit:   o golpe acerta? (precisão do golpe + estágios de precisão/evasão)
- can_act:     antes de agir: dormindo, congelado, paralisado ou recuou?
- use_move:    gasta o PP, calcula o dano e aplica os efeitos (status, atributos,
               dreno, recuo, cura, recuo do alvo...). Devolve um resumo com as frases
               que a tela mostra.
- end_of_turn: dano de queimadura e veneno no fim do turno.

Regras dos efeitos (iguais às dos jogos a partir da geração 7, simplificadas):
- Estágios de atributo vão de -6 a +6. +1 = x1,5; +2 = x2; -1 = x0,67; -2 = x0,5...
  (precisão e evasão usam outra escala: +1 = x1,33.)
- Paralisia: velocidade pela metade e 25% de chance de não agir.
- Queimadura: dano físico pela metade e perde 1/16 do HP por turno.
- Veneno: perde 1/8 do HP por turno.
- Sono: não age por 1 a 3 turnos.
- Congelamento: não age; 20% de chance por turno de descongelar.
- Fogo não queima, Elétrico não paralisa, Venenoso e Aço não envenenam, Gelo não congela.
- Só uma condição por vez (quem já está envenenado não pode ser paralisado).
"""
import math
import random

from .type_chart import get_stab, get_type_multiplier
from .variable_power import FAIL, OHKO_MOVES, fixed_damage, is_special_damage_move, variable_power

CRIT_CHANCE = 1 / 24
CRIT_CHANCE_BY_RATE = {0: 1 / 24, 1: 1 / 8, 2: 1 / 2}
CRIT_MULTIPLIER = 1.5
RANDOM_MIN = 0.85
RANDOM_MAX = 1.0
MAX_STAGE = 6

STAT_ATTRS = {
    'attack': 'attack', 'defense': 'defense', 'special-attack': 'sp_attack',
    'special-defense': 'sp_defense', 'speed': 'speed',
}
STAT_LABELS = {
    'attack': 'o ataque', 'defense': 'a defesa', 'special-attack': 'o ataque especial',
    'special-defense': 'a defesa especial', 'speed': 'a velocidade',
    'accuracy': 'a precisão', 'evasion': 'a evasão',
}
STATUS_INFLICTED = {
    'paralysis': 'foi paralisado', 'burn': 'foi queimado', 'poison': 'foi envenenado',
    'sleep': 'adormeceu', 'freeze': 'foi congelado',
}
STATUS_IMMUNE_TYPES = {
    'paralysis': {'electric'}, 'burn': {'fire'}, 'poison': {'poison', 'steel'},
    'freeze': {'ice'}, 'sleep': set(),
}
SELF_TARGETS = {'user', 'users-field', 'user-and-allies', 'user-or-ally', 'ally'}


# ---------- atributos com estágios ----------

def stage_multiplier(stage):
    return (2 + stage) / 2 if stage >= 0 else 2 / (2 - stage)


def accuracy_multiplier(stage):
    return (3 + stage) / 3 if stage >= 0 else 3 / (3 - stage)


def effective_stat(combatant, stat, ignore_drops=False, ignore_boosts=False):
    """Valor do atributo com os estágios (+1, -1...) e a paralisia aplicados."""
    stage = combatant.stages.get(stat, 0)
    if ignore_drops:
        stage = max(stage, 0)
    if ignore_boosts:
        stage = min(stage, 0)
    value = getattr(combatant, STAT_ATTRS[stat]) * stage_multiplier(stage)
    if stat == 'speed' and combatant.status == 'paralysis':
        value /= 2
    return max(1, int(value))


# ---------- antes de agir ----------

def check_hit(move, rng=random, attacker=None, defender=None):
    """Sorteia se o golpe acerta. Precisão None significa que nunca erra."""
    if move.accuracy is None:
        return True
    accuracy = move.accuracy
    if attacker is not None and defender is not None:
        stage = attacker.stages.get('accuracy', 0) - defender.stages.get('evasion', 0)
        accuracy *= accuracy_multiplier(max(-MAX_STAGE, min(MAX_STAGE, stage)))
    return rng.randint(1, 100) <= accuracy


def can_act(combatant, rng=random):
    """
    Confere se o pokemon consegue agir neste turno.
    Devolve (consegue, frase). A frase pode vir mesmo quando consegue (ex.: "acordou!").
    """
    name = combatant.name
    if combatant.flinched:
        return False, f"{name} recuou e não conseguiu atacar!"
    if combatant.status == 'sleep':
        if combatant.sleep_turns > 0:
            combatant.sleep_turns -= 1
            return False, f"{name} está dormindo."
        combatant.status = ''
        return True, f"{name} acordou!"
    if combatant.status == 'freeze':
        if rng.random() < 0.2:
            combatant.status = ''
            return True, f"{name} descongelou!"
        return False, f"{name} está congelado e não consegue se mexer!"
    if combatant.status == 'paralysis' and rng.random() < 0.25:
        return False, f"{name} está paralisado e não consegue se mexer!"
    return True, ''


# ---------- usar o golpe ----------

def use_move(attacker, defender, move, rng=random):
    """
    Executa um golpe: gasta o PP, aplica dano e efeitos, e devolve um resumo.
    O parâmetro rng permite trocar o sorteio por um controlado (útil em testes).
    """
    result = {
        'move': move.name,
        'hit': False,
        'damage': 0,
        'effectiveness': 1.0,
        'critical': False,
        'messages': [],
    }
    attacker.spend_pp(move)

    if not check_hit(move, rng, attacker, defender):
        return result
    result['hit'] = True

    is_damaging = move.category != 'status' and (move.power is not None or is_special_damage_move(move))
    if is_damaging:
        _damaging_move(attacker, defender, move, rng, result)
    else:
        _status_move(attacker, defender, move, rng, result)
    return result


def _damaging_move(attacker, defender, move, rng, result):
    messages = result['messages']
    effectiveness = get_type_multiplier(move.type, defender.types)
    result['effectiveness'] = effectiveness
    if effectiveness == 0:
        return

    fixed = fixed_damage(attacker, defender, move, rng)
    if fixed == FAIL:
        messages.append("Mas falhou!")
        return

    if fixed is not None:
        # Dano exato: não usa tipo, STAB nem crítico (só a imunidade acima)
        result['effectiveness'] = 1.0
        total = _apply_damage(defender, fixed, move)
        if move.name in OHKO_MOVES:
            messages.append("Foi um nocaute em um golpe!")
    else:
        power = move.power or variable_power(attacker, defender, move, rng,
                                             pp_left=attacker.pp_left(move))
        hits = _number_of_hits(move, rng)
        total = 0
        for _ in range(hits):
            if defender.is_fainted:
                break
            damage, critical = _calculate_damage(attacker, defender, move, power, effectiveness, rng)
            result['critical'] = result['critical'] or critical
            total += _apply_damage(defender, damage, move)
        if hits > 1:
            messages.append(f"Acertou {hits} vezes!")

    result['damage'] = total
    _after_damage(attacker, defender, move, total, rng, result)


def _calculate_damage(attacker, defender, move, power, effectiveness, rng):
    critical = rng.random() < CRIT_CHANCE_BY_RATE.get(move.crit_rate, 1 / 2)
    # No crítico, quedas de ataque e aumentos de defesa são ignorados (regra oficial)
    if move.category == 'fisico':
        attack = effective_stat(attacker, 'attack', ignore_drops=critical)
        defense = effective_stat(defender, 'defense', ignore_boosts=critical)
    else:
        attack = effective_stat(attacker, 'special-attack', ignore_drops=critical)
        defense = effective_stat(defender, 'special-defense', ignore_boosts=critical)

    # Fórmula oficial de dano base
    base = ((2 * attacker.level // 5 + 2) * power * attack // defense) // 50 + 2
    modifier = (
        get_stab(move.type, attacker.types)
        * effectiveness
        * rng.uniform(RANDOM_MIN, RANDOM_MAX)
        * (CRIT_MULTIPLIER if critical else 1.0)
        * (0.5 if attacker.status == 'burn' and move.category == 'fisico' else 1.0)
    )
    return max(1, math.floor(base * modifier)), critical


def _apply_damage(defender, damage, move):
    damage = min(damage, defender.current_hp)
    defender.current_hp -= damage
    defender.damage_taken += damage
    defender.damage_taken_category = move.category
    return damage


def _number_of_hits(move, rng):
    if not move.max_hits or move.max_hits <= 1:
        return 1
    if move.min_hits == move.max_hits:
        return move.max_hits
    if (move.min_hits, move.max_hits) == (2, 5):
        # chance oficial: 2 e 3 golpes = 35% cada, 4 e 5 golpes = 15% cada
        return rng.choice((2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3, 4, 4, 4, 5, 5, 5))
    return rng.randint(move.min_hits or 1, move.max_hits)


def _after_damage(attacker, defender, move, damage, rng, result):
    """Dreno, recuo, efeitos secundários com chance e o recuo (flinch) do alvo."""
    messages = result['messages']

    if move.move_id is None and move.name == 'struggle':
        recoil = max(1, attacker.max_hp // 4)
        attacker.current_hp = max(0, attacker.current_hp - recoil)
        messages.append(f"{attacker.name} se machucou com o esforço!")
    elif move.drain and damage:
        amount = max(1, damage * abs(move.drain) // 100)
        if move.drain > 0:
            healed = _heal(attacker, amount)
            if healed:
                messages.append(f"{defender.name} teve a energia drenada!")
        else:
            attacker.current_hp = max(0, attacker.current_hp - amount)
            messages.append(f"{attacker.name} sofreu dano de recuo!")

    if move.ailment and move.ailment_chance and not defender.is_fainted:
        if rng.randint(1, 100) <= move.ailment_chance:
            _inflict(defender, move.ailment, rng, messages, primary=False)

    if move.stat_changes and move.stat_chance and rng.randint(1, 100) <= move.stat_chance:
        # damage-raise: muda quem usa (ex.: Close Combat, Flame Charge); damage-lower: muda o alvo
        who = attacker if move.effect_category == 'damage-raise' else defender
        if not who.is_fainted:
            _change_stats(who, move.stat_changes, messages)

    if move.flinch_chance and not defender.is_fainted:
        if rng.randint(1, 100) <= move.flinch_chance:
            defender.flinched = True   # só tem efeito se o alvo ainda não agiu neste turno


def _status_move(attacker, defender, move, rng, result):
    """Golpes sem dano: mudam atributos, causam condições ou curam."""
    messages = result['messages']
    before = len(messages)
    self_move = move.target in SELF_TARGETS

    if move.name == 'rest':
        if attacker.current_hp < attacker.max_hp:
            attacker.current_hp = attacker.max_hp
            attacker.status, attacker.sleep_turns = 'sleep', 2
            messages.append(f"{attacker.name} dormiu e recuperou toda a energia!")
        return _nothing_happened(messages, before)

    if move.healing:
        healed = _heal(attacker, max(1, attacker.max_hp * move.healing // 100))
        if healed:
            messages.append(f"{attacker.name} recuperou {healed} de HP!")
        else:
            messages.append(f"O HP de {attacker.name} já está cheio!")

    if move.ailment in STATUS_INFLICTED:
        chance = move.ailment_chance or 100
        if rng.randint(1, 100) <= chance:
            _inflict(attacker if self_move else defender, move.ailment, rng, messages, primary=True)

    if move.stat_changes:
        chance = move.stat_chance or 100
        if rng.randint(1, 100) <= chance:
            if self_move:
                _change_stats(attacker, move.stat_changes, messages)
            else:
                # net-good-stats contra o oponente: as quedas vão no alvo
                # (ex.: Growl), e os aumentos em quem usa.
                _change_stats(defender, [c for c in move.stat_changes if c['change'] < 0], messages)
                _change_stats(attacker, [c for c in move.stat_changes if c['change'] > 0], messages)

    _nothing_happened(messages, before)


def _nothing_happened(messages, before):
    if len(messages) == before:
        messages.append("Mas nada aconteceu.")


def _heal(combatant, amount):
    healed = min(amount, combatant.max_hp - combatant.current_hp)
    combatant.current_hp += healed
    return healed


def _inflict(target, ailment, rng, messages, primary):
    """Tenta causar uma condição. primary=True quando é o efeito principal do golpe."""
    if ailment not in STATUS_INFLICTED:
        if primary:
            messages.append("(Esse efeito ainda não existe no jogo.)")
        return False
    immune = any(t in STATUS_IMMUNE_TYPES[ailment] for t in target.types if t)
    if target.status or immune:
        if primary:
            messages.append("Mas falhou!")
        return False
    target.status = ailment
    if ailment == 'sleep':
        target.sleep_turns = rng.randint(1, 3)
    messages.append(f"{target.name} {STATUS_INFLICTED[ailment]}!")
    return True


def _change_stats(target, changes, messages):
    for change in changes:
        stat, amount = change['stat'], change['change']
        if stat not in STAT_LABELS:
            continue
        current = target.stages.get(stat, 0)
        new = max(-MAX_STAGE, min(MAX_STAGE, current + amount))
        label = STAT_LABELS[stat]
        if new == current:
            word = 'subir' if amount > 0 else 'cair'
            messages.append(f"{label.capitalize()} de {target.name} não pode {word} mais!")
            continue
        target.stages[stat] = new
        if amount > 0:
            verb = 'aumentou muito' if amount >= 2 else 'aumentou'
        else:
            verb = 'diminuiu muito' if amount <= -2 else 'diminuiu'
        messages.append(f"{label.capitalize()} de {target.name} {verb}!")


# ---------- fim do turno ----------

def end_of_turn(combatant):
    """Queimadura e veneno tiram HP no fim do turno. Devolve (dano, frase) ou (0, '')."""
    if combatant.is_fainted:
        return 0, ''
    if combatant.status == 'burn':
        damage = max(1, combatant.max_hp // 16)
        text = f"{combatant.name} sofreu com a queimadura!"
    elif combatant.status == 'poison':
        damage = max(1, combatant.max_hp // 8)
        text = f"{combatant.name} sofreu com o veneno!"
    else:
        return 0, ''
    damage = min(damage, combatant.current_hp)
    combatant.current_hp -= damage
    return damage, text

