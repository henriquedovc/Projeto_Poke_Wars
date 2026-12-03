"""
O que acontece quando um pokemon usa um golpe.

- check_hit:   o golpe acerta? (precisão + estágios de precisão/evasão + clima + gravidade)
- can_act:     antes de agir: dormindo, congelado, recuou, confuso ou paralisado? (volatile.py)
- use_move:    gasta o PP, confere se o golpe falha / é bloqueado (Protect, alvo voando...),
               calcula o dano e aplica os efeitos. Devolve um resumo com as frases da tela.
- end_of_turn: dano de queimadura, veneno e veneno grave (o resto do fim do turno está em
               volatile.end_of_turn_effects).

Ordem de um golpe dentro de use_move (regras oficiais da geração 9, simplificadas):
    1. gasta o PP (não gasta no 2º turno de golpes carregados nem na fúria do Outrage)
    2. falhas antes de tudo: Fake Out fora do 1º turno, Sucker Punch, Dream Eater, golpes que
       dependem de itens/habilidades/gênero/dupla (que o jogo não tem), etc.
    3. golpes de 2 turnos: no 1º turno só carregam (Solar Beam) ou somem (Fly, Dig...)
    4. tipo final do golpe (Weather Ball, Hidden Power, Electrify, Ion Deluge...)
    5. contra o alvo: está semi-invulnerável? protegido (Protect e família)? terreno psíquico?
       Magic Coat devolve? Snatch rouba?
    6. precisão (OHKO tem regra própria; Lock-On, Telekinesis e Minimize garantem o acerto)
    7. dano (com Substitute, Endure, False Swipe) ou efeito de status (status_moves.py)
    8. depois: Explosion desmaia, Hyper Beam precisa recarregar, Outrage continua, etc.

O jogo não tem habilidades, itens segurados nem gênero: golpes que dependem disso falham
(listas em move_data.py) e nenhum modificador de habilidade/item entra na conta.
"""
import math
import random
from dataclasses import asdict, replace

from . import status_moves
from .effects import (FIELD_TARGETS, MAX_STAGE, SELF_TARGETS, STAT_ATTRS, STAT_LABELS,  # noqa: F401
                      STATUS_IMMUNE_TYPES, STATUS_INFLICTED, accuracy_multiplier, change_stats,
                      confuse, effective_stat, fraction, has_type, heal, inflict, is_grounded,
                      lose_hp, stage_multiplier)
from .field import Field
from .move_data import (BINDING_MOVES, BREAK_PROTECT, BYPASS_PROTECT, CHARGE_MOVES, CRASH_MOVES,
                        CONSECUTIVE_PROTECT, DEFROST_MOVES, FALSE_SWIPE_MOVES, FIRST_TURN_MOVES,
                        GRAVITY_BANNED, HALF_HP_COST_MOVES, HEALING_MOVES, HIDDEN_POWER_TYPES,
                        HITS_INVULNERABLE, IGNORE_DEFENSE_STAGES, MINIMIZE_PUNISHERS,
                        NO_ESCAPE_MOVES, PHYSICAL_NO_CONTACT, POWDER_MOVES, PROTECT_MOVES,
                        RAMPAGE_MOVES, RECHARGE_MOVES, REFLECTABLE_EXTRA, ROLLOUT_MOVES,
                        SCREEN_BREAKERS, SECRET_POWER, SELF_KO_MOVES, SEMI_INVULNERABLE_MOVES,
                        SOUND_MOVES, SPECIAL_CONTACT, SPECIAL_VS_DEFENSE, SPINNERS,
                        SPREAD_TARGETS, SUB_BYPASS, TYPE_WITHOUT_ITEM, NOT_SNATCHABLE)
from .type_chart import get_stab, get_type_multiplier
from .variable_power import (FAIL, OHKO_MOVES, fixed_damage, is_special_damage_move,
                             variable_power)
from .volatile import can_act, clear_lock, status_damage  # noqa: F401  (can_act: usado pelos testes)

# Chance de crítico por estágio (geração 7+): 0 = 1/24, 1 = 1/8, 2 = 1/2, 3 ou mais = sempre.
CRIT_CHANCE = 1 / 24
CRIT_CHANCE_BY_RATE = {0: 1 / 24, 1: 1 / 8, 2: 1 / 2}
CRIT_MULTIPLIER = 1.5
RANDOM_MIN = 0.85
RANDOM_MAX = 1.0


# ---------- pequenas regras ----------

def makes_contact(move):
    if move.category == 'fisico':
        return move.name not in PHYSICAL_NO_CONTACT
    return move.name in SPECIAL_CONTACT


def targets_foe(move):
    """O golpe mira no oponente? (False para golpes em si mesmo e de campo)"""
    if move.name == 'curse':
        return False   # tratado em status_moves (Fantasma mira o alvo, mas passa pelo Protect)
    return move.target not in SELF_TARGETS and move.target not in FIELD_TARGETS


def is_reflectable(move):
    """Magic Coat devolve golpes de status contra o alvo (condição, baixar atributo, etc.)."""
    if move.category != 'status' or not targets_foe(move):
        return False
    if move.name in REFLECTABLE_EXTRA:
        return True
    if move.effect_category in ('ailment', 'swagger', 'force-switch'):
        return move.name not in ('curse', 'perish-song')
    return any(c['change'] < 0 for c in move.stat_changes)


def is_snatchable(move):
    return (move.category == 'status' and move.target in SELF_TARGETS
            and move.name not in NOT_SNATCHABLE)


def end_of_turn(combatant):
    """Queimadura, veneno e veneno grave no fim do turno. Devolve (dano, frase) ou (0, '')."""
    return status_damage(combatant)


# ---------- precisão ----------

def check_hit(move, rng=random, attacker=None, defender=None, field=None):
    """
    Sorteia se o golpe acerta. Precisão None significa que nunca erra.
    Com atacante e alvo: estágios de precisão/evasão, clima (Thunder, Hurricane, Blizzard),
    gravidade (x5/3), Lock-On, Telekinesis, Minimize e Toxic de pokemon Venenoso.
    """
    name = move.name
    if attacker is not None and defender is not None:
        if attacker.volatile.get('lock_on') and name not in OHKO_MOVES:
            return True
        if defender.volatile.get('telekinesis') and name not in OHKO_MOVES:
            return True
        if name in MINIMIZE_PUNISHERS and defender.volatile.get('minimize'):
            return True
        if name == 'toxic' and has_type(attacker, 'poison'):
            return True
    accuracy = move.accuracy
    if field is not None:
        if name in ('thunder', 'hurricane', 'bleakwind-storm', 'wildbolt-storm', 'sandsear-storm',
                    'springtide-storm') and field.weather == 'rain':
            return True
        if name in ('thunder', 'hurricane') and field.weather == 'sun':
            accuracy = 50
        if name == 'blizzard' and field.weather in ('hail', 'snow'):
            return True
    if name in OHKO_MOVES and attacker is not None and defender is not None:
        # OHKO: 30% + diferença de nível (Sheer Cold de quem não é Gelo: 20%), sem estágios
        base = 20 if (name == 'sheer-cold' and not has_type(attacker, 'ice')) else 30
        return rng.randint(1, 100) <= base + attacker.level - defender.level
    if accuracy is None:
        return True
    if attacker is not None and defender is not None:
        evasion = defender.stages.get('evasion', 0)
        if evasion > 0 and (defender.volatile.get('foresight') or defender.volatile.get('miracle_eye')
                            or name in IGNORE_DEFENSE_STAGES):
            evasion = 0
        stage = attacker.stages.get('accuracy', 0) - evasion
        accuracy *= accuracy_multiplier(max(-MAX_STAGE, min(MAX_STAGE, stage)))
    if field is not None and field.room('gravity'):
        accuracy = accuracy * 5 / 3
    return rng.randint(1, 100) <= accuracy


# ---------- usar o golpe ----------

def use_move(attacker, defender, move, rng=random, field=None, called=False):
    """
    Executa um golpe: gasta o PP, aplica dano e efeitos, e devolve um resumo.
    O parâmetro rng permite trocar o sorteio por um controlado (útil em testes).
    field = campo da batalha (clima, terreno, telas...). Sem ele, usa um campo vazio.
    called=True: golpe chamado por outro (Metronome, Sleep Talk...): não gasta PP.
    """
    field = field if field is not None else Field()
    result = {
        'move': move.name,
        'hit': False,
        'damage': 0,
        'effectiveness': 1.0,
        'critical': False,
        'messages': [],
        'failed': False,     # o golpe falhou ("Mas falhou!")
        'blocked': False,    # protegido / fora de alcance / imune
        'charging': False,   # 1º turno de golpe de 2 turnos
    }
    volatile = attacker.volatile
    continuing = _is_continuation(attacker, move)
    if not continuing and not called:
        attacker.spend_pp(move)

    # Histórico usado por outros golpes (Encore, Disable, Copycat, Stomping Tantrum...)
    attacker.turn_flags['previous_failed'] = volatile.get('last_move_failed', False)
    attacker.turn_flags['previous_move'] = volatile.get('last_move', '')
    attacker.turn_flags['field_last_move'] = field.last_move
    if not called:
        _remember_move(attacker, move, field)

    _execute(attacker, defender, move, rng, field, result, continuing)
    _after_use(attacker, defender, move, rng, field, result, continuing)
    if not called:
        volatile['last_move_failed'] = bool(result['failed'] or result['blocked']
                                            or (not result['hit'] and not result['charging']))
    return result


def _is_continuation(attacker, move):
    """2º turno de um golpe carregado, ou continuação de Outrage/Rollout/Uproar/Bide."""
    for key in ('charging', 'locked'):
        data = attacker.volatile.get(key)
        if data and data.get('move', {}).get('name') == move.name:
            return True
    return False


def _remember_move(attacker, move, field):
    volatile = attacker.volatile
    if move.name not in CONSECUTIVE_PROTECT:
        volatile.pop('protect_count', None)
    if move.name != 'rage':
        volatile.pop('rage', None)
    if move.name != 'destiny-bond':
        volatile.pop('destiny_bond', None)
    volatile.pop('grudge', None)
    if move.name not in ('struggle', 'recharge'):
        volatile['last_move'] = move.name
        volatile['last_move_id'] = move.move_id
        field.last_move = move.name
        if move.move_id is not None:
            used = set(volatile.get('used_moves') or [])
            used.add(move.move_id)
            volatile['used_moves'] = sorted(used)


def _fail(result, text="Mas falhou!"):
    result['hit'] = True
    result['failed'] = True
    result['messages'].append(text)


def _execute(attacker, defender, move, rng, field, result, continuing):
    messages = result['messages']
    name = move.name

    # 2. Falhas antes de tudo
    reason = _pre_fail(attacker, defender, move, field, continuing)
    if reason:
        _fail(result, reason)
        if name in CRASH_MOVES:
            _crash(attacker, messages)
        return

    # 3. Golpes de 2 turnos: 1º turno
    if name == 'bide':
        if _bide(attacker, defender, move, rng, field, result, continuing):
            return
    elif not continuing and (name in CHARGE_MOVES or name in SEMI_INVULNERABLE_MOVES):
        if _start_charge(attacker, defender, move, field, result):
            return
    elif continuing and attacker.volatile.get('charging'):
        attacker.volatile.pop('charging')
        attacker.volatile.pop('invulnerable', None)
        if name == 'sky-drop':
            defender.volatile.pop('sky_dropped', None)
            defender.volatile.pop('invulnerable', None)

    # 4. Tipo final do golpe
    move = replace(move, type=_move_type(attacker, move, field))
    if name in ('future-sight', 'doom-desire'):
        _future_attack(attacker, defender, move, field, result)
        return

    # 5. Contra o alvo
    if targets_foe(move):
        if defender.is_fainted:
            _fail(result, "Mas não havia alvo!")
            return
        if _blocked(attacker, defender, move, rng, field, result):
            if name in CRASH_MOVES:
                _crash(attacker, messages)
            return
        if move.category == 'status':
            if defender.turn_flags.get('magic_coat') and is_reflectable(move):
                messages.append(f"{defender.name} devolveu o golpe com o Magic Coat!")
                defender.turn_flags.pop('magic_coat')
                result['hit'] = True
                if check_hit(move, rng, defender, attacker, field):
                    _status_move(defender, attacker, move, rng, field, result)
                return
    elif is_snatchable(move) and defender.turn_flags.get('snatch'):
        defender.turn_flags.pop('snatch')
        messages.append(f"{defender.name} roubou o efeito do golpe!")
        result['hit'] = True
        _status_move(defender, attacker, move, rng, field, result)
        return

    # 6. Precisão
    if targets_foe(move) and not check_hit(move, rng, attacker, defender, field):
        if name in CRASH_MOVES:
            messages.append("Mas errou!")
            _crash(attacker, messages)
        return
    result['hit'] = True

    # 7. Dano ou status
    is_damaging = move.category != 'status' and (bool(move.power) or is_special_damage_move(move))
    if is_damaging:
        _damaging_move(attacker, defender, move, rng, field, result)
    else:
        _status_move(attacker, defender, move, rng, field, result)


# ---------- falhas antes de tudo ----------

def _pre_fail(attacker, defender, move, field, continuing):
    """Motivo para o golpe falhar antes de fazer qualquer coisa ('' = não falha)."""
    from .move_data import (ABILITY_MOVES_FAIL, DOUBLES_ONLY_MOVES, GENDER_MOVES_FAIL,
                            ITEM_MOVES_FAIL, PVP_SWITCH_MOVES, SWITCH_ONLY_MOVES)
    name = move.name
    volatile = attacker.volatile
    if continuing:
        return ''
    # No PvP, Baton Pass e Shed Tail funcionam se houver alguém da equipe para entrar
    pvp_switch = name in PVP_SWITCH_MOVES and field.pvp and attacker.can_switch
    if (name in ITEM_MOVES_FAIL or name in ABILITY_MOVES_FAIL or name in GENDER_MOVES_FAIL
            or name in DOUBLES_ONLY_MOVES or (name in SWITCH_ONLY_MOVES and not pvp_switch)):
        return "Mas falhou!"
    if name in FIRST_TURN_MOVES and volatile.get('turns_active', 0) > 0:
        return "Mas falhou!"
    if name in ('sucker-punch', 'thunderclap'):
        chosen = defender.chosen_move
        if defender.has_moved or chosen is None or chosen.category == 'status':
            return "Mas falhou!"
    if name == 'focus-punch' and attacker.turn_flags.get('focus_lost'):
        return f"{attacker.name} perdeu a concentração e não atacou!"
    if name == 'shell-trap' and not attacker.turn_flags.get('shell_trap_hit'):
        return "A armadilha de casco não foi ativada."
    if name in OHKO_MOVES and defender.level > attacker.level:
        return "Mas falhou!"   # OHKO nunca pega alvo de nível maior (falha antes da precisão)
    if name == 'sheer-cold' and has_type(defender, 'ice'):
        return f"Não afeta {defender.name}..."   # Gen 7+: Sheer Cold não pega tipo Gelo
    if name == 'dream-eater' and defender.status != 'sleep':
        return "Mas falhou!"
    if name in ('snore', 'sleep-talk') and attacker.status != 'sleep':
        return "Mas falhou!"
    if name == 'last-resort':
        others = [m for m in attacker.moves if m.name != 'last-resort']
        used = set(volatile.get('used_moves') or [])
        if not others or any(m.move_id not in used for m in others):
            return "Mas falhou!"
    if name == 'synchronoise':
        mine = {t for t in attacker.types if t}
        if not mine & {t for t in defender.types if t}:
            return "Mas falhou!"
    if name == 'burn-up' and not has_type(attacker, 'fire'):
        return "Mas falhou!"
    if name == 'double-shock' and not has_type(attacker, 'electric'):
        return "Mas falhou!"
    if name == 'steel-roller' and not field.terrain:
        return "Mas falhou!"
    if name == 'aurora-veil' and field.weather not in ('hail', 'snow'):
        return "Mas falhou!"
    if name in ('spit-up', 'swallow') and not volatile.get('stockpile'):
        return "Mas falhou!"
    if name in GRAVITY_BANNED and field.room('gravity'):
        return "A gravidade impede esse golpe!"
    if name in HEALING_MOVES and volatile.get('heal_block'):
        return "Heal Block: não pode se curar!"
    if name == 'sky-drop' and (defender.volatile.get('substitute') or defender.weight >= 200):
        return "Mas falhou!"
    if name in ('healing-wish', 'lunar-dance') and not attacker.can_switch:
        return "Mas falhou!"
    if name == 'destiny-bond' and attacker.turn_flags.get('previous_move') == 'destiny-bond' \
            and not attacker.turn_flags.get('previous_failed'):
        return "Mas falhou!"
    if name == 'no-retreat' and volatile.get('no_retreat'):
        return "Mas falhou!"
    if name in CONSECUTIVE_PROTECT or name in ('quick-guard', 'wide-guard', 'crafty-shield', 'mat-block'):
        if attacker.turn_flags.get('moves_last'):
            return "Mas falhou!"   # proteção só funciona se alguém ainda vai agir depois
    if name in ('electrify', 'me-first') and defender.has_moved:
        return "Mas falhou!"
    return ''


# ---------- golpes de 2 turnos ----------

def _start_charge(attacker, defender, move, field, result):
    """1º turno: carrega ou some. Devolve True se só carregou (o golpe sai no próximo turno)."""
    name = move.name
    messages = result['messages']
    charge = CHARGE_MOVES.get(name)
    if charge:
        if charge.get('stat'):
            stat, amount = charge['stat']
            change_stats(attacker, [{'stat': stat, 'change': amount}], messages)
        if charge.get('skip_weather') and charge['skip_weather'] == field.weather:
            return False   # sol forte: Solar Beam sai na hora; chuva: Electro Shot sai na hora
        messages.insert(0, f"{attacker.name} {charge['msg']}")
    else:
        kind, text = SEMI_INVULNERABLE_MOVES[name]
        if name == 'sky-drop':
            defender.volatile['sky_dropped'] = True
            defender.volatile['invulnerable'] = 'fly'
        attacker.volatile['invulnerable'] = kind
        messages.append(f"{attacker.name} {text}")
    attacker.volatile['charging'] = {'move': asdict(move)}
    result['hit'] = True
    result['charging'] = True
    return True


def _bide(attacker, defender, move, rng, field, result, continuing):
    """
    Bide: acumula energia por 2 turnos (o de uso e o seguinte) e no 3º devolve o dobro
    do dano recebido nesse tempo. Ignora tipo e precisão. Devolve True se só acumulou.
    """
    messages = result['messages']
    volatile = attacker.volatile
    if not continuing:
        volatile['locked'] = {'kind': 'bide', 'move': asdict(move), 'turns': 1, 'stored': 0}
        result['hit'] = True
        result['charging'] = True
        messages.append(f"{attacker.name} está acumulando energia!")
        return True
    locked = volatile['locked']
    if locked['turns'] > 0:
        locked['turns'] -= 1
        result['hit'] = True
        result['charging'] = True
        messages.append(f"{attacker.name} está acumulando energia!")
        return True
    volatile.pop('locked')
    messages.append(f"{attacker.name} liberou a energia!")
    stored = locked.get('stored', 0)
    result['hit'] = True
    if not stored or defender.is_fainted:
        _fail(result)
        return True
    if defender.protected and defender.protected in PROTECT_MOVES:
        result['blocked'] = True
        messages.append(f"{defender.name} se protegeu!")
        return True
    result['damage'] = _deal_damage(attacker, defender, 2 * stored, move, result)
    return True


def _future_attack(attacker, defender, move, field, result):
    """Future Sight / Doom Desire: o ataque chega 2 turnos depois, no fim do turno."""
    side = field.side(defender)
    if side.get('future'):
        _fail(result)
        return
    attack = effective_stat(attacker, 'special-attack', field=field)
    side['future'] = {'turns': 3, 'name': move.name, 'type': move.type, 'power': move.power or 120,
                      'level': attacker.level, 'attack': attack,
                      'stab': get_stab(move.type, attacker.types)}
    result['hit'] = True
    text = 'previu um ataque!' if move.name == 'future-sight' else 'escolheu o Doom Desire como destino!'
    result['messages'].append(f"{attacker.name} {text}")


def future_attack_damage(future, target, field, rng=random):
    """Dano do Future Sight quando ele chega (usa o ataque de quem usou, guardado no uso)."""
    effectiveness = get_type_multiplier(future['type'], target.types)
    if effectiveness == 0:
        return 0
    defense = effective_stat(target, 'special-defense', field=field)
    base = ((2 * future['level'] // 5 + 2) * future['power'] * future['attack'] // defense) // 50 + 2
    damage = base * future['stab'] * effectiveness * rng.uniform(RANDOM_MIN, RANDOM_MAX)
    return max(1, math.floor(damage))


# ---------- tipo do golpe ----------

WEATHER_BALL_TYPES = {'sun': 'fire', 'rain': 'water', 'sand': 'rock', 'hail': 'ice', 'snow': 'ice'}
TERRAIN_PULSE_TYPES = {'electric': 'electric', 'grassy': 'grass', 'misty': 'fairy',
                       'psychic': 'psychic'}


def hidden_power_type(ivs):
    """Tipo do Hidden Power pela fórmula oficial (bit mais baixo de cada IV)."""
    order = ('iv_hp', 'iv_ataque', 'iv_defesa', 'iv_velocidade', 'iv_ataque_especial',
             'iv_defesa_especial')
    value = sum(((ivs.get(key, 0) or 0) % 2) << index for index, key in enumerate(order))
    return HIDDEN_POWER_TYPES[value * 15 // 63]


def _move_type(attacker, move, field):
    name = move.name
    move_type = move.type
    if name in TYPE_WITHOUT_ITEM:
        move_type = TYPE_WITHOUT_ITEM[name]
    elif name == 'weather-ball' and field.weather:
        move_type = WEATHER_BALL_TYPES[field.weather]
    elif name == 'terrain-pulse' and field.terrain and is_grounded(attacker, field):
        move_type = TERRAIN_PULSE_TYPES[field.terrain]
    elif name == 'hidden-power' and attacker.ivs:
        move_type = hidden_power_type(attacker.ivs)
    elif name == 'revelation-dance':
        move_type = next((t for t in attacker.types if t), move_type)
    if attacker.turn_flags.get('electrified'):
        move_type = 'electric'
    elif field.ion_deluge and move_type == 'normal':
        move_type = 'electric'
    return move_type


# ---------- bloqueios contra o alvo ----------

def _blocked(attacker, defender, move, rng, field, result):
    """Semi-invulnerável, Protect, guardas de lado, terreno psíquico, pó. True = bloqueado."""
    messages = result['messages']
    name = move.name

    invulnerable = defender.volatile.get('invulnerable')
    if invulnerable and not attacker.volatile.get('lock_on'):
        hits = HITS_INVULNERABLE.get(invulnerable, {})
        poison_toxic = name == 'toxic' and has_type(attacker, 'poison')
        if name not in hits and not poison_toxic:
            result['blocked'] = True
            messages.append(f"{defender.name} está fora de alcance!")
            return True

    if defender.protected and name not in BYPASS_PROTECT:
        info = PROTECT_MOVES.get(defender.protected)
        if info is not None and (move.category != 'status' or info['blocks_status']):
            result['blocked'] = True
            messages.append(f"{defender.name} se protegeu!")
            if makes_contact(move):
                _protect_contact(attacker, defender, info, messages)
            return True
    if name in BREAK_PROTECT and defender.protected:
        defender.protected = ''
        messages.append(f"{attacker.name} rompeu a proteção de {defender.name}!")

    guards = field.guards[str(defender.side or 2)]
    if guards and name not in BYPASS_PROTECT:
        if ('quick-guard' in guards and move.priority > 0) or \
                ('wide-guard' in guards and move.target in SPREAD_TARGETS) or \
                ('crafty-shield' in guards and move.category == 'status') or \
                ('mat-block' in guards and move.category != 'status'):
            result['blocked'] = True
            messages.append(f"{defender.name} se protegeu!")
            return True

    if (field.terrain == 'psychic' and move.priority > 0 and is_grounded(defender, field)):
        result['blocked'] = True
        messages.append(f"O terreno psíquico protegeu {defender.name}!")
        return True

    if name in POWDER_MOVES and has_type(defender, 'grass'):
        result['blocked'] = True
        messages.append(f"Não afeta {defender.name}...")
        return True

    if attacker.turn_flags.get('powder') and move.type == 'fire':
        lost = lose_hp(attacker, fraction(attacker, 4))
        result['blocked'] = True
        messages.append(f"O pó explodiu quando {attacker.name} usou um golpe de fogo! (-{lost} HP)")
        return True
    return False


def _protect_contact(attacker, defender, info, messages):
    """Efeito de encostar em King's Shield, Spiky Shield, Baneful Bunker etc."""
    effect = info.get('contact')
    if not effect:
        return
    if effect == 'damage':
        lose_hp(attacker, fraction(attacker, 8))
        messages.append(f"{attacker.name} se machucou nos espinhos!")
    elif effect in ('poison', 'burn'):
        inflict(attacker, effect, random, messages, primary=False)
    else:
        stat, amount = effect
        change_stats(attacker, [{'stat': stat, 'change': amount}], messages)


def _crash(attacker, messages):
    """High Jump Kick e cia.: errou, perde metade do HP máximo."""
    lost = lose_hp(attacker, max(1, attacker.max_hp // 2))
    if lost:
        messages.append(f"{attacker.name} caiu e se machucou!")


# ---------- golpes de dano ----------

def type_effectiveness(attacker, defender, move, field):
    """Efetividade com as exceções oficiais (Freeze-Dry, Flying Press, Thousand Arrows...)."""
    move_type = move.type
    types = [t for t in defender.types if t]
    if move.name == 'struggle':
        return 1.0
    effectiveness = 1.0
    for defender_type in types:
        multiplier = get_type_multiplier(move_type, [defender_type])
        if multiplier == 0:
            if defender_type == 'ghost' and move_type in ('normal', 'fighting') \
                    and defender.volatile.get('foresight'):
                multiplier = 1
            elif defender_type == 'dark' and move_type == 'psychic' \
                    and defender.volatile.get('miracle_eye'):
                multiplier = 1
            elif defender_type == 'flying' and move_type == 'ground' \
                    and (is_grounded(defender, field) or move.name == 'thousand-arrows'):
                multiplier = 1
        if move.name == 'freeze-dry' and defender_type == 'water':
            multiplier = 2
        if move.name == 'flying-press':
            multiplier *= get_type_multiplier('flying', [defender_type])
        effectiveness *= multiplier
    if move_type == 'ground' and effectiveness and not is_grounded(defender, field) \
            and not has_type(defender, 'flying') and move.name != 'thousand-arrows':
        effectiveness = 0   # Magnet Rise / Telekinesis
    if move_type == 'fire' and defender.volatile.get('tar_shot'):
        effectiveness *= 2
    return effectiveness


def _damaging_move(attacker, defender, move, rng, field, result):
    messages = result['messages']
    name = move.name
    effectiveness = type_effectiveness(attacker, defender, move, field)
    result['effectiveness'] = effectiveness
    if effectiveness == 0:
        result['blocked'] = True
        if name in CRASH_MOVES:
            _crash(attacker, messages)
        return
    if name == 'sky-drop' and has_type(defender, 'flying'):
        result['effectiveness'] = 0
        return

    fixed = fixed_damage(attacker, defender, move, rng)
    if fixed == FAIL:
        _fail(result)
        return

    if fixed is not None:
        # Dano exato: não usa tipo, STAB nem crítico (só a imunidade acima)
        result['effectiveness'] = 1.0
        total = _deal_damage(attacker, defender, fixed, move, result)
        if name in OHKO_MOVES and defender.is_fainted:
            messages.append("Foi um nocaute em um golpe!")
    else:
        if name in SCREEN_BREAKERS:
            side = field.side(defender)
            if any(side.get(k) for k in ('reflect', 'light_screen', 'aurora_veil')):
                for key in ('reflect', 'light_screen', 'aurora_veil'):
                    side.pop(key, None)
                messages.append("As barreiras do oponente se quebraram!")
        if name == 'spectral-thief':
            stolen = {s: v for s, v in defender.stages.items() if v > 0}
            if stolen:
                for stat, value in stolen.items():
                    defender.stages[stat] = 0
                    attacker.stages[stat] = min(MAX_STAGE, attacker.stages.get(stat, 0) + value)
                messages.append(f"{attacker.name} roubou os aumentos de {defender.name}!")
        if name == 'present':
            roll = rng.random()
            if roll < 0.2:   # 20%: cura o alvo em 1/4
                healed = heal(defender, fraction(defender, 4))
                result['effectiveness'] = 1.0
                messages.append(f"{defender.name} recuperou {healed} de HP!" if healed
                                else f"O HP de {defender.name} já está cheio!")
                return
            attacker.turn_flags['present_power'] = 40 if roll < 0.6 else (80 if roll < 0.9 else 120)

        hits = _number_of_hits(attacker, move, rng)
        party = list(attacker.party_attacks or [attacker.base_attack]) if name == 'beat-up' else []
        total = 0
        landed = 0
        for hit_number in range(1, hits + 1):
            if defender.is_fainted:
                break
            attacker.turn_flags['hit_number'] = hit_number
            if hit_number > 1 and name in ('triple-kick', 'triple-axel', 'population-bomb') \
                    and not check_hit(move, rng, attacker, defender, field):
                break
            if party:
                attacker.turn_flags['beat_up_power'] = 5 + party[hit_number - 1] // 10
            power = _power(attacker, defender, move, rng, field)
            damage, critical = _calculate_damage(attacker, defender, move, power, effectiveness,
                                                 rng, field)
            result['critical'] = result['critical'] or critical
            total += _deal_damage(attacker, defender, damage, move, result)
            landed += 1
        if landed > 1:
            messages.append(f"Acertou {landed} vezes!")
        if move.type == 'electric':
            attacker.volatile.pop('charge', None)   # Charge vale para um golpe elétrico só

    result['damage'] = total
    _after_damage(attacker, defender, move, total, rng, field, result)


def _number_of_hits(attacker, move, rng):
    if move.name == 'beat-up':
        return max(1, len(attacker.party_attacks or [1]))
    if move.name in ('triple-kick', 'triple-axel'):
        return 3
    if move.name == 'population-bomb':
        return 10
    if not move.max_hits or move.max_hits <= 1:
        return 1
    if move.min_hits == move.max_hits:
        return move.max_hits
    if (move.min_hits, move.max_hits) == (2, 5):
        # chance oficial: 2 e 3 golpes = 35% cada, 4 e 5 golpes = 15% cada
        return rng.choice((2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3, 4, 4, 4, 5, 5, 5))
    return rng.randint(move.min_hits or 1, move.max_hits)


def _power(attacker, defender, move, rng, field):
    """Poder final do golpe (variável + dobras por situação: Facade, Hex, Brine, clima...)."""
    name = move.name
    power = variable_power(attacker, defender, move, rng, pp_left=attacker.pp_left(move))
    if power is None:
        power = move.power or 1
    weather, terrain = field.weather, field.terrain
    double = (
        (name == 'facade' and attacker.status in ('burn', 'poison', 'toxic', 'paralysis'))
        or (name in ('hex', 'infernal-parade') and defender.status)
        or (name in ('venoshock', 'barb-barrage') and defender.status in ('poison', 'toxic'))
        or (name == 'brine' and defender.current_hp * 2 <= defender.max_hp)
        or (name == 'payback' and defender.has_moved)
        or (name in ('avalanche', 'revenge') and attacker.hit_by_foe)
        or (name == 'assurance' and defender.damage_taken > 0)
        or (name in ('fishious-rend', 'bolt-beak') and not defender.has_moved)
        or (name == 'lash-out' and attacker.stats_lowered)
        or (name in ('stomping-tantrum', 'temper-flare') and attacker.turn_flags.get('previous_failed'))
        or (name == 'smelling-salts' and defender.status == 'paralysis')
        or (name == 'wake-up-slap' and defender.status == 'sleep')
        or (name == 'retaliate' and field.side(attacker).get('fainted_last_turn') == field.turn)
        or (name == 'acrobatics')   # sem item segurado (o jogo não tem itens): poder dobrado
        or (name in ('weather-ball',) and weather)
        or (name == 'terrain-pulse' and terrain and is_grounded(attacker, field))
        or (name == 'rising-voltage' and terrain == 'electric' and is_grounded(defender, field))
    )
    if double:
        power *= 2
    if name in ('solar-beam', 'solar-blade') and weather in ('rain', 'sand', 'hail', 'snow'):
        power //= 2
    if name == 'expanding-force' and terrain == 'psychic' and is_grounded(attacker, field):
        power = power * 3 // 2
    if name == 'misty-explosion' and terrain == 'misty' and is_grounded(attacker, field):
        power = power * 3 // 2
    if name == 'psyblade' and terrain == 'electric':
        power = power * 3 // 2
    if name == 'grav-apple' and field.room('gravity'):
        power = power * 3 // 2
    return max(1, power)


def _crit_stage(attacker, defender, move, field):
    if field.side(defender).get('lucky_chant'):
        return -1
    if attacker.volatile.get('laser_focus'):
        return 3
    return (move.crit_rate or 0) + (2 if attacker.volatile.get('focus_energy') else 0)


def _calculate_damage(attacker, defender, move, power, effectiveness, rng, field=None):
    field = field if field is not None else Field()
    name = move.name
    stage = _crit_stage(attacker, defender, move, field)
    critical = stage >= 0 and (stage >= 3 or rng.random() < CRIT_CHANCE_BY_RATE.get(stage, 1 / 2))

    physical = move.category == 'fisico'
    if name in ('photon-geyser', 'shell-side-arm'):
        physical = (effective_stat(attacker, 'attack', field=field)
                    > effective_stat(attacker, 'special-attack', field=field))
    # No crítico, quedas de ataque e aumentos de defesa são ignorados (regra oficial)
    if name == 'foul-play':
        attack = effective_stat(defender, 'attack', ignore_drops=critical, field=field)
    elif name == 'body-press':
        attack = effective_stat(attacker, 'defense', ignore_drops=critical, field=field)
    else:
        attack = effective_stat(attacker, 'attack' if physical else 'special-attack',
                                ignore_drops=critical, field=field)
    defense_stat = 'defense' if (physical or name in SPECIAL_VS_DEFENSE) else 'special-defense'
    if name in IGNORE_DEFENSE_STAGES:
        saved = defender.stages.get(defense_stat, 0)
        defender.stages[defense_stat] = 0
        defense = effective_stat(defender, defense_stat, field=field)
        defender.stages[defense_stat] = saved
    else:
        defense = effective_stat(defender, defense_stat, ignore_boosts=critical, field=field)
    # Clima: areia dá Def. Esp. x1,5 ao Pedra; neve dá Defesa x1,5 ao Gelo
    if field.weather == 'sand' and defense_stat == 'special-defense' and has_type(defender, 'rock'):
        defense = defense * 3 // 2
    if field.weather == 'snow' and defense_stat == 'defense' and has_type(defender, 'ice'):
        defense = defense * 3 // 2

    # Fórmula oficial de dano base
    base = ((2 * attacker.level // 5 + 2) * power * attack // max(1, defense)) // 50 + 2
    modifier = (
        _weather_modifier(move, field)
        * (CRIT_MULTIPLIER if critical else 1.0)
        * rng.uniform(RANDOM_MIN, RANDOM_MAX)
        * get_stab(move.type, attacker.types)
        * effectiveness
        * (0.5 if attacker.status == 'burn' and physical and name != 'facade' else 1.0)
        * _other_modifiers(attacker, defender, move, effectiveness, critical, physical, field)
    )
    return max(1, math.floor(base * modifier)), critical


def _weather_modifier(move, field):
    weather = field.weather
    if weather == 'sun':
        if move.type == 'fire' or move.name == 'hydro-steam':
            return 1.5
        if move.type == 'water':
            return 0.5
    if weather == 'rain':
        if move.type == 'water':
            return 1.5
        if move.type == 'fire':
            return 0.5
    return 1.0


def _other_modifiers(attacker, defender, move, effectiveness, critical, physical, field):
    name = move.name
    modifier = 1.0
    # Telas (só fora do crítico): metade do dano numa batalha 1x1
    side = field.side(defender)
    if not critical and name not in SCREEN_BREAKERS:
        if side.get('aurora_veil') or (physical and side.get('reflect')) \
                or (not physical and side.get('light_screen')):
            modifier *= 0.5
    # Terrenos (quem está no chão)
    terrain = field.terrain
    if terrain and is_grounded(attacker, field):
        boosted = {'electric': 'electric', 'grassy': 'grass', 'psychic': 'psychic'}.get(terrain)
        if move.type == boosted:
            modifier *= 1.3
    if terrain == 'misty' and move.type == 'dragon' and is_grounded(defender, field):
        modifier *= 0.5
    if terrain == 'grassy' and name in ('earthquake', 'bulldoze', 'magnitude') \
            and is_grounded(defender, field):
        modifier *= 0.5
    if field.room('mud_sport') and move.type == 'electric':
        modifier /= 3
    if field.room('water_sport') and move.type == 'fire':
        modifier /= 3
    if attacker.volatile.get('charge') and move.type == 'electric':
        modifier *= 2
    if name in ('collision-course', 'electro-drift') and effectiveness > 1:
        modifier *= 5461 / 4096
    if name in MINIMIZE_PUNISHERS and defender.volatile.get('minimize'):
        modifier *= 2
    invulnerable = defender.volatile.get('invulnerable')
    if invulnerable:
        modifier *= HITS_INVULNERABLE.get(invulnerable, {}).get(name, 1)
    if attacker.turn_flags.get('me_first'):
        modifier *= 1.5
    return modifier


def _deal_damage(attacker, defender, damage, move, result):
    """
    Tira o HP do alvo (ou do Substitute dele). Aplica Endure, False Swipe, Rage, Bide,
    Rage Fist, Focus Punch, Shell Trap, Beak Blast, Destiny Bond e Grudge.
    Devolve o dano causado (no substituto também conta, para o dreno).
    """
    messages = result['messages']
    substitute = defender.volatile.get('substitute')
    if substitute and attacker is not defender and move.name not in SOUND_MOVES:
        dealt = min(damage, substitute)
        left = substitute - dealt
        result['substitute'] = True
        if left > 0:
            defender.volatile['substitute'] = left
            if "O substituto recebeu o dano!" not in messages:
                messages.append("O substituto recebeu o dano!")
        else:
            defender.volatile.pop('substitute')
            messages.append(f"O substituto de {defender.name} se desfez!")
        return dealt

    if move.name in FALSE_SWIPE_MOVES:
        damage = min(damage, defender.current_hp - 1)
    if defender.endured and damage >= defender.current_hp:
        damage = defender.current_hp - 1
        messages.append(f"{defender.name} aguentou o golpe!")
    dealt = max(0, min(damage, defender.current_hp))
    defender.current_hp -= dealt
    defender.damage_taken += dealt
    defender.damage_taken_category = move.category
    if attacker is defender:
        return dealt
    defender.hit_by_foe = True
    volatile = defender.volatile
    volatile['hits_taken'] = volatile.get('hits_taken', 0) + 1
    locked = volatile.get('locked')
    if locked and locked.get('kind') == 'bide':
        locked['stored'] = locked.get('stored', 0) + dealt
    if defender.turn_flags.get('focus_punch'):
        defender.turn_flags['focus_lost'] = True
    if move.category == 'fisico':
        defender.turn_flags['shell_trap_hit'] = True
    if defender.turn_flags.get('beak_blast') and makes_contact(move):
        inflict(attacker, 'burn', random, messages, primary=False)
    if defender.is_fainted:
        if volatile.get('destiny_bond') and not attacker.is_fainted:
            attacker.current_hp = 0
            messages.append(f"{defender.name} levou {attacker.name} junto!")
        if volatile.get('grudge') and move.move_id is not None:
            attacker.pp_used[str(move.move_id)] = move.pp
            messages.append(f"O {move.name.replace('-', ' ')} de {attacker.name} perdeu todo o PP!")
    elif volatile.get('rage') and dealt:
        change_stats(defender, [{'stat': 'attack', 'change': 1}], messages)
    return dealt


def _after_damage(attacker, defender, move, damage, rng, field, result):
    """Dreno, recuo, efeitos secundários com chance, recuo (flinch) do alvo e efeitos únicos."""
    messages = result['messages']
    name = move.name
    behind_sub = result.get('substitute', False)

    if move.move_id is None and name == 'struggle':
        lose_hp(attacker, max(1, attacker.max_hp // 4))
        messages.append(f"{attacker.name} se machucou com o esforço!")
    elif move.drain and damage:
        amount = max(1, damage * abs(move.drain) // 100)
        if move.drain > 0:
            if heal(attacker, amount):
                messages.append(f"{defender.name} teve a energia drenada!")
        else:
            lose_hp(attacker, amount)
            messages.append(f"{attacker.name} sofreu dano de recuo!")

    # Fogo descongela o alvo
    if defender.status == 'freeze' and (move.type == 'fire' or name in ('scald', 'steam-eruption',
                                                                         'hydro-steam')):
        defender.status = ''
        messages.append(f"{defender.name} descongelou!")

    if not behind_sub and not defender.is_fainted:
        _secondary_ailment(attacker, defender, move, rng, field, messages)

    if move.stat_changes and move.stat_chance and rng.randint(1, 100) <= move.stat_chance:
        # damage-raise: muda quem usa (ex.: Close Combat, Flame Charge); damage-lower: muda o alvo
        if move.effect_category == 'damage-raise':
            if not attacker.is_fainted:
                change_stats(attacker, move.stat_changes, messages, field, attacker)
        elif not behind_sub and not defender.is_fainted:
            change_stats(defender, move.stat_changes, messages, field, attacker)

    if move.flinch_chance and not behind_sub and not defender.is_fainted:
        if rng.randint(1, 100) <= move.flinch_chance:
            defender.flinched = True   # só tem efeito se o alvo ainda não agiu neste turno
    if name in ('fake-out',) and not behind_sub:
        defender.flinched = True

    _unique_after_damage(attacker, defender, move, rng, field, result, behind_sub)


def _secondary_ailment(attacker, defender, move, rng, field, messages):
    """Efeito secundário com chance (queimar, paralisar, confundir, prender...)."""
    name = move.name
    if name == 'tri-attack':
        if rng.randint(1, 100) <= 20:
            inflict(defender, rng.choice(('paralysis', 'burn', 'freeze')), rng, messages, False,
                    field, attacker)
        return
    if name == 'dire-claw':
        if rng.randint(1, 100) <= 50:
            inflict(defender, rng.choice(('poison', 'paralysis', 'sleep')), rng, messages, False,
                    field, attacker)
        return
    if name == 'secret-power':
        if rng.randint(1, 100) <= 30:
            kind, value = SECRET_POWER[field.terrain]
            if kind == 'ailment':
                inflict(defender, value, rng, messages, False, field, attacker)
            else:
                change_stats(defender, [{'stat': value, 'change': -1}], messages, field, attacker)
        return
    # Golpes que prendem (Wrap, Fire Spin...) prendem sempre, mesmo se a PokeAPI não trouxer o 'trap'
    ailment = move.ailment or ('trap' if name in BINDING_MOVES else '')
    if not ailment:
        return
    chance = move.ailment_chance or (100 if name in BINDING_MOVES else 0)
    if not chance or rng.randint(1, 100) > chance:
        return
    if ailment in STATUS_INFLICTED:
        inflict(defender, ailment, rng, messages, False, field, attacker)
    elif ailment == 'confusion':
        confuse(defender, rng, messages, False, field, attacker)
    elif ailment == 'trap' or name in BINDING_MOVES:
        if not defender.volatile.get('bound'):
            defender.volatile['bound'] = {'turns': rng.choice((4, 5)), 'move': name}
            messages.append(f"{defender.name} foi preso pelo {name.replace('-', ' ')}!")
    elif ailment == 'silence':
        defender.volatile['throat_chop'] = 2
        messages.append(f"{defender.name} não consegue usar golpes de som!")


def _unique_after_damage(attacker, defender, move, rng, field, result, behind_sub):
    """Efeitos que só alguns golpes de dano têm."""
    messages = result['messages']
    name = move.name
    volatile = attacker.volatile
    if name in SPINNERS and not attacker.is_fainted:
        freed = [k for k in ('bound', 'leech_seed') if volatile.pop(k, None)]
        side = field.side(attacker)
        hazards = [k for k in ('spikes', 'toxic_spikes', 'stealth_rock', 'sticky_web') if side.pop(k, None)]
        if freed or hazards:
            messages.append(f"{attacker.name} se livrou das armadilhas!")
    if name == 'clear-smog' and not behind_sub and defender.stages:
        defender.stages = {}
        messages.append(f"Os atributos de {defender.name} voltaram ao normal!")
    if name == 'sparkling-aria' and defender.status == 'burn':
        defender.status = ''
        messages.append(f"A queimadura de {defender.name} sarou!")
    if name == 'smelling-salts' and defender.status == 'paralysis' and not behind_sub:
        defender.status = ''
        messages.append(f"{defender.name} não está mais paralisado!")
    if name == 'wake-up-slap' and defender.status == 'sleep' and not behind_sub:
        defender.status, defender.sleep_turns = '', 0
        messages.append(f"{defender.name} acordou!")
    if name == 'stone-axe':
        field.side(defender)['stealth_rock'] = 1
        messages.append("Pedras pontudas flutuam ao redor do oponente!")
    if name == 'ceaseless-edge':
        side = field.side(defender)
        side['spikes'] = min(3, side.get('spikes', 0) + 1)
        messages.append("Espinhos se espalharam ao redor do oponente!")
    if name in ('ice-spinner', 'steel-roller') and field.terrain:
        field.terrain, field.terrain_turns = '', 0
        messages.append("O terreno sumiu!")
    if name == 'burn-up':
        volatile['types'] = [t for t in attacker.types if t and t != 'fire'] or ['typeless']
        attacker.types = volatile['types']
        messages.append(f"{attacker.name} se queimou por completo!")
    if name == 'double-shock':
        volatile['types'] = [t for t in attacker.types if t and t != 'electric'] or ['typeless']
        attacker.types = volatile['types']
        messages.append(f"{attacker.name} usou toda a eletricidade!")
    if name == 'jaw-lock' and not defender.is_fainted:
        defender.volatile['no_escape'] = True
        volatile['no_escape'] = True
        messages.append("Nenhum dos dois consegue fugir!")
    elif name in NO_ESCAPE_MOVES and not behind_sub and not defender.is_fainted:
        defender.volatile['no_escape'] = True
        messages.append(f"{defender.name} não consegue mais fugir!")
    if name in ('smack-down', 'thousand-arrows') and not behind_sub and not defender.is_fainted:
        was_up = (has_type(defender, 'flying') or defender.volatile.get('magnet_rise')
                  or defender.volatile.get('telekinesis') or defender.volatile.get('invulnerable') == 'fly')
        defender.volatile['grounded'] = True
        for key in ('magnet_rise', 'telekinesis'):
            defender.volatile.pop(key, None)
        if defender.volatile.get('invulnerable') == 'fly':
            clear_lock(defender, attacker)
        if was_up:
            messages.append(f"{defender.name} caiu no chão!")
    if name == 'salt-cure' and not behind_sub and not defender.is_fainted:
        defender.volatile['salt_cure'] = True
        messages.append(f"{defender.name} está sendo salgado!")
    if name == 'syrup-bomb' and not behind_sub and not defender.is_fainted:
        defender.volatile['syrup_bomb'] = 3
        messages.append(f"{defender.name} ficou coberto de calda!")
    if name == 'rage':
        volatile['rage'] = True   # até usar outro golpe, cada dano recebido aumenta o ataque
    if name == 'fell-stinger' and defender.is_fainted:
        change_stats(attacker, [{'stat': 'attack', 'change': 3}], messages)
    if name == 'spit-up':
        _reset_stockpile(attacker, messages)
    if name in ('circle-throw', 'dragon-tail') and field.pvp and not defender.is_fainted \
            and not behind_sub and not defender.volatile.get('ingrain') and defender.can_switch:
        # PvP: o alvo é trocado por um pokemon aleatório da equipe dele (pvp.py faz a troca).
        field.switch_requests.append((defender.side, 'drag'))
    elif name in ('circle-throw', 'dragon-tail') and attacker.side == 1 and not field.pvp \
            and not defender.is_fainted and not behind_sub and not defender.volatile.get('ingrain'):
        # Numa batalha contra selvagem, arremessar o selvagem para longe acaba a batalha.
        field.outcome = {'status': 'ended', 'message': f"{defender.name} foi arremessado para longe!"}
        messages.append(f"{defender.name} foi arremessado para longe! A batalha acabou.")


def _reset_stockpile(combatant, messages):
    """Spit Up e Swallow gastam o Stockpile e tiram as defesas que ele deu."""
    volatile = combatant.volatile
    changes = []
    if volatile.get('stockpile_def'):
        changes.append({'stat': 'defense', 'change': -volatile['stockpile_def']})
    if volatile.get('stockpile_spd'):
        changes.append({'stat': 'special-defense', 'change': -volatile['stockpile_spd']})
    for key in ('stockpile', 'stockpile_def', 'stockpile_spd'):
        volatile.pop(key, None)
    if changes:
        change_stats(combatant, changes, messages)


# ---------- golpes de status ----------

def _status_move(attacker, defender, move, rng, field, result):
    """Golpes sem dano: os únicos ficam em status_moves.py; o resto segue os dados da PokeAPI."""
    messages = result['messages']
    before = len(messages)
    name = move.name
    if targets_foe(move) and defender.volatile.get('substitute') and name not in SUB_BYPASS:
        _fail(result)
        return
    if name == 'thunder-wave' and get_type_multiplier(move.type, defender.types) == 0:
        result['effectiveness'] = 0
        result['blocked'] = True
        return

    handled = status_moves.run(attacker, defender, move, rng, field, result)
    if handled is None:
        _generic_status(attacker, defender, move, rng, field, result)
    elif handled is False and not result['failed']:
        if len(messages) == before:
            _fail(result)
        else:   # a função já explicou o motivo (ex.: "já tem um substituto")
            result['failed'] = True
    if len(messages) == before and not result['failed']:
        messages.append("Mas nada aconteceu.")


def _generic_status(attacker, defender, move, rng, field, result):
    """Golpes de status comuns: curar, causar condição/confusão, mudar atributos."""
    messages = result['messages']
    self_move = move.target in SELF_TARGETS

    if move.healing > 0:
        healed = heal(attacker, max(1, attacker.max_hp * move.healing // 100))
        if healed:
            messages.append(f"{attacker.name} recuperou {healed} de HP!")
        else:
            messages.append(f"O HP de {attacker.name} já está cheio!")

    swagger = move.effect_category == 'swagger'
    if swagger and move.stat_changes:
        # Swagger, Flatter, Toxic Thread e Tar Shot mudam os atributos do ALVO
        change_stats(defender, move.stat_changes, messages, field, attacker)

    if move.ailment in STATUS_INFLICTED:
        chance = move.ailment_chance or 100
        if rng.randint(1, 100) <= chance:
            target = attacker if self_move else defender
            inflict(target, move.ailment, rng, messages, primary=not swagger, field=field,
                    source=attacker)
    elif move.ailment == 'confusion':
        confuse(defender, rng, messages, primary=True, field=field, source=attacker)

    if move.stat_changes and not swagger:
        chance = move.stat_chance or 100
        if rng.randint(1, 100) <= chance:
            if self_move:
                change_stats(attacker, move.stat_changes, messages, field, attacker)
            else:
                # Golpes contra o oponente: as quedas vão no alvo (ex.: Growl), e os aumentos
                # em quem usa (ex.: Decorate é a exceção, tratada em status_moves).
                change_stats(defender, [c for c in move.stat_changes if c['change'] < 0],
                             messages, field, attacker)
                change_stats(attacker, [c for c in move.stat_changes if c['change'] > 0],
                             messages, field, attacker)


# ---------- depois do golpe ----------

def _after_use(attacker, defender, move, rng, field, result, continuing):
    """Efeitos que acontecem acertando ou não: Explosion, recarga, fúria, rolagem, sequências."""
    messages = result['messages']
    name = move.name
    volatile = attacker.volatile
    landed = result['hit'] and not result['failed'] and not result['blocked'] and not result['charging']

    if name in SELF_KO_MOVES and not (result['failed'] and not result['hit']):
        if not attacker.is_fainted:
            attacker.current_hp = 0
    if name in HALF_HP_COST_MOVES and not result['failed']:
        lose_hp(attacker, math.ceil(attacker.max_hp / 2))

    if name in RECHARGE_MOVES and landed:
        volatile['recharge'] = True

    if name in RAMPAGE_MOVES and not result['charging']:
        locked = volatile.get('locked')
        if not continuing:
            volatile['locked'] = {'kind': 'rampage', 'move': asdict(move), 'turns': rng.choice((1, 2))}
        elif locked:
            locked['turns'] -= 1
            if locked['turns'] <= 0:
                volatile.pop('locked')
                messages.append(f"{attacker.name} se cansou da fúria!")
                confuse(attacker, rng, messages, primary=False, field=field)

    if name in ROLLOUT_MOVES:
        locked = volatile.get('locked')
        if not landed:
            volatile.pop('locked', None)
        else:
            count = (locked or {}).get('count', 0) + 1
            if count >= 5:
                volatile.pop('locked', None)
            else:
                volatile['locked'] = {'kind': 'rollout', 'move': asdict(move), 'count': count}

    if name == 'uproar':
        locked = volatile.get('locked')
        if not continuing:
            volatile['locked'] = {'kind': 'uproar', 'move': asdict(move), 'turns': 2}
            field.rooms['uproar'] = 1
            messages.append(f"{attacker.name} começou um alvoroço!")
            for combatant in (attacker, defender):
                if combatant.status == 'sleep':
                    combatant.status, combatant.sleep_turns = '', 0
                    messages.append(f"{combatant.name} acordou com o barulho!")
        elif locked:
            locked['turns'] -= 1
            if locked['turns'] <= 0:
                volatile.pop('locked')
                messages.append(f"{attacker.name} se acalmou.")

    # Sequências: Fury Cutter, Echoed Voice (contam acertos seguidos do mesmo golpe)
    streak = volatile.get('streak') or {}
    if landed:
        count = streak.get('count', 0) + 1 if streak.get('name') == name else 1
        volatile['streak'] = {'name': name, 'count': count}
    else:
        volatile.pop('streak', None)
