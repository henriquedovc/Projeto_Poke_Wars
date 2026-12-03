"""
Efeitos "voláteis": duram só enquanto o pokemon está em campo (somem quando ele sai/desmaia).

Ficam em Combatant.volatile (salvo em BattleParticipant.volatile, JSON). Chaves usadas:
    confusion: turnos       leech_seed: True        bound: {'turns', 'move'}   no_escape: True
    toxic_turns: n (veneno grave, dano n/16)        protect_count: usos seguidos do Protect
    charging: {'move'}      invulnerable: 'fly'|'dig'|'dive'|'shadow'   sky_dropped: True
    recharge: True          locked: {'kind': 'rampage'|'rollout'|'uproar'|'bide', 'move', 'turns', ...}
    disable: {'move','turns'}   taunt: turnos   torment: True   encore: {'move','turns'}
    heal_block / embargo / throat_chop / magnet_rise / telekinesis / laser_focus / lock_on / syrup_bomb: turnos
    yawn: turnos   perish: contagem   nightmare / curse / ingrain / aqua_ring / octolock / salt_cure: True
    substitute: HP do substituto    focus_energy / charge / defense_curl / minimize / rage / foresight /
    miracle_eye / grounded / tar_shot / destiny_bond / grudge / imprison / no_retreat: True
    stockpile: n (+ stockpile_def / stockpile_spd: quanto subiu)   types / stats / transform /
    move_slots / weight_loss: mudanças "permanentes" na batalha (combatant.apply_volatile_overrides)
    last_move / last_move_id / last_move_failed / streak / used_moves / hits_taken / turns_active:
    histórico usado por Encore, Disable, Fury Cutter, Last Resort, Rage Fist, Fake Out...

Aqui ficam: o que impede de agir (can_act), golpes bloqueados (move_restriction), golpe
obrigatório (forced_move: carregando, recarregando, fúria...), fuga impedida (can_escape),
os efeitos do fim do turno (end_of_turn_effects) e as armadilhas na entrada (entry_hazards).
"""
import math
import random

from .effects import (STATUS_INFLICTED, change_stats, effective_stat, fraction, has_type, heal,
                      inflict, is_grounded, lose_hp)
from .field import ROOM_LABELS, SIDE_LABELS, TERRAIN_END, WEATHER_END
from .move_data import DEFROST_MOVES, GRAVITY_BANNED, HEALING_MOVES, SOUND_MOVES
from .type_chart import get_type_multiplier

# Etiquetas curtas para a tela de batalha (views.py)
VOLATILE_LABELS = {
    'confusion': 'CONFUSO', 'leech_seed': 'SEMENTE', 'bound': 'PRESO', 'no_escape': 'SEM FUGA',
    'substitute': 'SUBSTITUTO', 'charging': 'CARREGANDO', 'invulnerable': 'FORA DE ALCANCE',
    'recharge': 'RECARREGANDO', 'locked': 'EM FÚRIA', 'disable': 'DESATIVADO', 'taunt': 'PROVOCADO',
    'torment': 'ATORMENTADO', 'encore': 'ENCORE', 'heal_block': 'SEM CURA', 'yawn': 'SONOLENTO',
    'perish': 'PERISH', 'nightmare': 'PESADELO', 'curse': 'AMALDIÇOADO', 'ingrain': 'RAÍZES',
    'aqua_ring': 'AQUA RING', 'focus_energy': 'FOCADO', 'magnet_rise': 'LEVITANDO',
    'telekinesis': 'TELECINESE', 'throat_chop': 'SEM SOM', 'octolock': 'OCTOLOCK',
    'salt_cure': 'SALGADO', 'sky_dropped': 'NO AR', 'stockpile': 'STOCKPILE', 'destiny_bond': 'DESTINY BOND',
}


# ---------- golpe obrigatório ----------

def _battle_move(data):
    from .combatant import BattleMove   # import aqui dentro: combatant.py importa este arquivo
    return BattleMove(**data)


def recharge_move():
    """Golpe "falso" do turno de recarga (Hyper Beam...): o pokemon só descansa."""
    return _battle_move({'name': 'recharge', 'type': 'normal', 'category': 'status',
                         'power': None, 'accuracy': None})


def forced_move(combatant):
    """
    Golpe que o pokemon É OBRIGADO a usar neste turno (o jogador não escolhe):
    recarregando (Hyper Beam), 2º turno de golpe carregado (Solar Beam, Fly...) ou preso
    numa sequência (Outrage, Rollout, Uproar, Bide). None = escolhe normalmente.
    """
    volatile = combatant.volatile
    if volatile.get('recharge'):
        return recharge_move()
    for key in ('charging', 'locked'):
        data = volatile.get(key)
        if data and data.get('move'):
            return _battle_move(data['move'])
    return None


def forced_reason(combatant):
    """Frase curta para a tela explicar o golpe obrigatório."""
    volatile = combatant.volatile
    if volatile.get('recharge'):
        return 'precisa recarregar'
    if volatile.get('charging'):
        return 'vai soltar o golpe carregado'
    locked = volatile.get('locked') or {}
    return {'rampage': 'está em fúria', 'rollout': 'está rolando', 'uproar': 'está fazendo alvoroço',
            'bide': 'está acumulando energia'}.get(locked.get('kind'), '')


def clear_lock(combatant, opponent=None):
    """O golpe em sequência foi interrompido (não conseguiu agir, errou...): solta tudo."""
    volatile = combatant.volatile
    charging = volatile.pop('charging', None)
    volatile.pop('invulnerable', None)
    volatile.pop('locked', None)
    if charging and charging['move']['name'] == 'sky-drop' and opponent is not None:
        opponent.volatile.pop('sky_dropped', None)
        opponent.volatile.pop('invulnerable', None)


# ---------- golpes bloqueados ----------

def move_restriction(combatant, move, opponent=None, field=None):
    """
    Motivo para o pokemon NÃO poder escolher esse golpe agora ('' = pode).
    Disable, Taunt, Torment, Encore, Heal Block, Throat Chop, Imprison e Gravity.
    """
    volatile = combatant.volatile
    name = move.name
    encore = volatile.get('encore')
    if encore and name != encore['move']:
        return f"Encore: só pode usar {encore['move'].replace('-', ' ')}."
    disable = volatile.get('disable')
    if disable and name == disable['move']:
        return f"{name.replace('-', ' ')} está desativado."
    if volatile.get('taunt') and move.category == 'status':
        return "Provocado: não pode usar golpes de status."
    if volatile.get('torment') and name == volatile.get('last_move') and name != 'struggle':
        return "Atormentado: não pode repetir o mesmo golpe."
    if volatile.get('heal_block') and name in HEALING_MOVES:
        return "Heal Block: não pode usar golpes de cura."
    if volatile.get('throat_chop') and name in SOUND_MOVES:
        return "Throat Chop: não pode usar golpes de som."
    if (opponent is not None and opponent.volatile.get('imprison')
            and name in {m.name for m in opponent.moves}):
        return "Imprison: o oponente selou esse golpe."
    if field is not None and field.room('gravity') and name in GRAVITY_BANNED:
        return "A gravidade impede esse golpe."
    return ''


# ---------- fuga ----------

def can_escape(combatant, field=None):
    """
    Dá para fugir? (regra oficial: Fantasma sempre foge, desde a geração 6)
    Devolve (pode, motivo).
    """
    if has_type(combatant, 'ghost'):
        return True, ''
    volatile = combatant.volatile
    if volatile.get('bound'):
        return False, f"{combatant.name} está preso e não consegue fugir!"
    if volatile.get('no_escape') or volatile.get('octolock') or volatile.get('no_retreat'):
        return False, f"{combatant.name} não consegue fugir!"
    if volatile.get('ingrain'):
        return False, f"{combatant.name} está enraizado e não consegue fugir!"
    if field is not None and field.room('fairy_lock'):
        return False, "O Fairy Lock impede a fuga neste turno!"
    return True, ''


# ---------- antes de agir ----------

def can_act(combatant, rng=random, move=None, field=None):
    """
    Confere se o pokemon consegue agir neste turno. Ordem oficial: sono, congelamento,
    recuo (flinch), confusão, paralisia. Devolve (consegue, frase). A frase pode vir mesmo
    quando consegue (ex.: "acordou!"). Se a confusão o fez se machucar, o dano já foi
    tirado e fica em combatant.turn_flags['confusion_damage'].
    """
    name = combatant.name
    notes = []
    combatant.turn_flags.pop('confusion_damage', None)
    if combatant.status == 'sleep':
        if combatant.sleep_turns > 0:
            combatant.sleep_turns -= 1
            if move is not None and move.name in ('sleep-talk', 'snore'):
                return True, f"{name} está dormindo."
            return False, f"{name} está dormindo."
        combatant.status = ''
        combatant.volatile.pop('nightmare', None)
        notes.append(f"{name} acordou!")
    if combatant.status == 'freeze':
        if (move is not None and move.name in DEFROST_MOVES) or rng.random() < 0.2:
            combatant.status = ''
            notes.append(f"{name} descongelou!")
        else:
            return False, f"{name} está congelado e não consegue se mexer!"
    if combatant.flinched:
        return False, ' '.join(notes + [f"{name} recuou e não conseguiu atacar!"])
    if combatant.volatile.get('confusion'):
        combatant.volatile['confusion'] -= 1
        if combatant.volatile['confusion'] <= 0:
            combatant.volatile.pop('confusion')
            notes.append(f"{name} não está mais confuso!")
        else:
            notes.append(f"{name} está confuso!")
            if rng.random() < 1 / 3:   # geração 7+: 1/3 de chance de se machucar
                damage = confusion_damage(combatant, rng, field)
                lost = lose_hp(combatant, damage)
                combatant.turn_flags['confusion_damage'] = lost
                return False, ' '.join(notes + ["Atingiu a si mesmo de tanta confusão!"])
    if combatant.status == 'paralysis' and rng.random() < 0.25:
        return False, ' '.join(notes + [f"{name} está paralisado e não consegue se mexer!"])
    return True, ' '.join(notes)


def confusion_damage(combatant, rng=random, field=None):
    """Golpe de 40 de poder, físico, sem tipo, no próprio pokemon (com estágios, sem crítico)."""
    attack = effective_stat(combatant, 'attack', field=field)
    defense = effective_stat(combatant, 'defense', field=field)
    base = ((2 * combatant.level // 5 + 2) * 40 * attack // defense) // 50 + 2
    return max(1, math.floor(base * rng.uniform(0.85, 1.0)))


# ---------- armadilhas na entrada ----------

def entry_hazards(combatant, field):
    """
    Quando um pokemon entra em campo (o próximo da equipe), as armadilhas do lado dele agem.
    Devolve a lista de frases (o HP já fica descontado).
    """
    side = field.side(combatant)
    messages = []
    if side.get('stealth_rock'):
        multiplier = get_type_multiplier('rock', combatant.types)
        lost = lose_hp(combatant, max(1, int(combatant.max_hp * multiplier / 8)))
        if lost:
            messages.append(f"Pedras pontudas machucaram {combatant.name}!")
    grounded = is_grounded(combatant, field)
    if grounded and side.get('spikes'):
        divisor = {1: 8, 2: 6}.get(side['spikes'], 4)
        lose_hp(combatant, fraction(combatant, divisor))
        messages.append(f"{combatant.name} se machucou nos espinhos!")
    if grounded and side.get('toxic_spikes'):
        if has_type(combatant, 'poison'):
            side.pop('toxic_spikes')
            messages.append(f"{combatant.name} absorveu os espinhos venenosos!")
        else:
            ailment = 'toxic' if side['toxic_spikes'] >= 2 else 'poison'
            inflict(combatant, ailment, random, messages, primary=False, field=field)
    if grounded and side.get('sticky_web'):
        messages.append(f"{combatant.name} caiu na teia pegajosa!")
        change_stats(combatant, [{'stat': 'speed', 'change': -1}], messages)
    return messages


# ---------- fim do turno ----------

def _countdown(volatile, key):
    """Diminui um contador; devolve True quando ele acabou agora."""
    if not volatile.get(key):
        return False
    if isinstance(volatile[key], dict):
        volatile[key]['turns'] -= 1
        done = volatile[key]['turns'] <= 0
    else:
        volatile[key] -= 1
        done = volatile[key] <= 0
    if done:
        volatile.pop(key)
    return done


ENDING_MESSAGES = {
    'taunt': "{name} não está mais provocado.",
    'encore': "O Encore de {name} acabou.",
    'disable': "O golpe de {name} não está mais desativado.",
    'heal_block': "{name} pode se curar de novo.",
    'magnet_rise': "O campo magnético de {name} sumiu.",
    'telekinesis': "{name} saiu da telecinese.",
    'throat_chop': "{name} pode usar golpes de som de novo.",
    'embargo': "{name} pode usar itens de novo.",
    'syrup_bomb': "{name} se livrou da calda.",
}


def end_of_turn_effects(combatants, field, rng, emit):
    """
    Tudo o que acontece no fim do turno, na ordem oficial (aproximada da geração 9).
    combatants = [lado 1, lado 2]. emit(kind, combatant, messages, damage) cria o evento
    da tela ('residual' quando o HP muda, 'info' quando é só aviso).
    """
    def alive():
        return [c for c in combatants if not c.is_fainted]

    def opponent_of(combatant):
        return next((c for c in combatants if c is not combatant), None)

    # 1. Clima: acaba ou machuca (areia e granizo)
    if field.weather:
        field.weather_turns -= 1
        if field.weather_turns <= 0:
            emit('info', combatants[0], [WEATHER_END[field.weather]])
            field.weather = ''
        elif field.weather in ('sand', 'hail'):
            safe = {'sand': {'rock', 'ground', 'steel'}, 'hail': {'ice'}}[field.weather]
            for combatant in alive():
                if any(has_type(combatant, t) for t in safe):
                    continue
                if combatant.volatile.get('invulnerable') in ('dig', 'dive'):
                    continue
                lost = lose_hp(combatant, fraction(combatant, 16))
                text = 'pela tempestade de areia' if field.weather == 'sand' else 'pelo granizo'
                emit('residual', combatant, [f"{combatant.name} foi atingido {text}!"], lost)

    # 2. Future Sight / Doom Desire
    for combatant in alive():
        side = field.side(combatant)
        future = side.get('future')
        if not future:
            continue
        future['turns'] -= 1
        if future['turns'] > 0:
            continue
        side.pop('future')
        from .damage import future_attack_damage   # evita import circular
        damage = future_attack_damage(future, combatant, field, rng)
        lost = lose_hp(combatant, damage)
        label = future['name'].replace('-', ' ').title()
        emit('residual', combatant, [f"{combatant.name} foi atingido pelo {label}!"], lost)

    # 3. Wish
    for combatant in alive():
        side = field.side(combatant)
        wish = side.get('wish')
        if not wish:
            continue
        wish['turns'] -= 1
        if wish['turns'] > 0:
            continue
        side.pop('wish')
        healed = heal(combatant, wish['hp'])
        if healed:
            emit('residual', combatant, [f"O desejo se realizou! {combatant.name} recuperou HP."], 0)

    # 4. Terreno de grama cura 1/16
    if field.terrain == 'grassy':
        for combatant in alive():
            if is_grounded(combatant, field) and heal(combatant, fraction(combatant, 16)):
                emit('residual', combatant, [f"A grama curou {combatant.name}."], 0)

    # 5. Aqua Ring e Ingrain curam 1/16
    for combatant in alive():
        for key, text in (('aqua_ring', 'O Aqua Ring curou {name}.'),
                          ('ingrain', '{name} absorveu nutrientes pelas raízes.')):
            if combatant.volatile.get(key) and heal(combatant, fraction(combatant, 16)):
                emit('residual', combatant, [text.format(name=combatant.name)], 0)

    # 6. Leech Seed: tira 1/8 e cura quem está do outro lado
    for combatant in alive():
        if not combatant.volatile.get('leech_seed'):
            continue
        other = opponent_of(combatant)
        if other is None or other.is_fainted:
            continue   # regra oficial: sem ninguém em campo do outro lado, a semente não drena
        lost = lose_hp(combatant, fraction(combatant, 8))
        heal(other, lost)
        emit('residual', combatant, [f"A semente drenou a energia de {combatant.name}!"], lost)

    # 7. Queimadura, veneno e veneno grave
    for combatant in alive():
        lost, text = status_damage(combatant)
        if lost:
            emit('residual', combatant, [text], lost)

    # 8. Pesadelo (dormindo) e maldição: 1/4
    for combatant in alive():
        if combatant.volatile.get('nightmare'):
            if combatant.status == 'sleep':
                lost = lose_hp(combatant, fraction(combatant, 4))
                emit('residual', combatant, [f"{combatant.name} está tendo um pesadelo!"], lost)
            else:
                combatant.volatile.pop('nightmare')
        if not combatant.is_fainted and combatant.volatile.get('curse'):
            lost = lose_hp(combatant, fraction(combatant, 4))
            emit('residual', combatant, [f"{combatant.name} sofreu com a maldição!"], lost)

    # 9. Presos (Wrap, Bind, Fire Spin...): 1/8 por turno
    for combatant in alive():
        bound = combatant.volatile.get('bound')
        if not bound:
            continue
        label = bound['move'].replace('-', ' ')
        other = opponent_of(combatant)
        if bound['turns'] <= 0 or other is None or other.is_fainted:
            combatant.volatile.pop('bound')
            emit('info', combatant, [f"{combatant.name} se libertou do {label}!"])
            continue
        bound['turns'] -= 1
        lost = lose_hp(combatant, fraction(combatant, 8))
        emit('residual', combatant, [f"{combatant.name} está sofrendo com o {label}!"], lost)

    # 10. Octolock, Salt Cure e Syrup Bomb
    for combatant in alive():
        volatile = combatant.volatile
        if volatile.get('octolock'):
            messages = []
            change_stats(combatant, [{'stat': 'defense', 'change': -1},
                                     {'stat': 'special-defense', 'change': -1}], messages)
            emit('info', combatant, [f"O Octolock apertou {combatant.name}!"] + messages)
        if volatile.get('salt_cure'):
            divisor = 4 if (has_type(combatant, 'water') or has_type(combatant, 'steel')) else 8
            lost = lose_hp(combatant, fraction(combatant, divisor))
            emit('residual', combatant, [f"{combatant.name} está sofrendo com o sal!"], lost)
        if volatile.get('syrup_bomb') and not combatant.is_fainted:
            messages = []
            change_stats(combatant, [{'stat': 'speed', 'change': -1}], messages)
            emit('info', combatant, [f"A calda grudenta pegou em {combatant.name}!"] + messages)

    # 11. Contadores que acabam
    for combatant in alive():
        volatile = combatant.volatile
        for key, text in ENDING_MESSAGES.items():
            if _countdown(volatile, key):
                emit('info', combatant, [text.format(name=combatant.name)])
        for key in ('laser_focus', 'lock_on'):
            _countdown(volatile, key)

    # 12. Yawn: dorme no fim do turno seguinte
    for combatant in alive():
        if combatant.volatile.get('yawn'):
            combatant.volatile['yawn'] -= 1
            if combatant.volatile['yawn'] <= 0:
                combatant.volatile.pop('yawn')
                messages = []
                if inflict(combatant, 'sleep', rng, messages, primary=False, field=field):
                    emit('info', combatant, messages)

    # 13. Perish Song
    for combatant in alive():
        if 'perish' not in combatant.volatile:
            continue
        combatant.volatile['perish'] -= 1
        count = combatant.volatile['perish']
        if count <= 0:
            lost = lose_hp(combatant, combatant.current_hp)
            emit('residual', combatant, [f"A contagem do Perish Song de {combatant.name} chegou a 0!"], lost)
        else:
            emit('info', combatant, [f"A contagem do Perish Song de {combatant.name} caiu para {count}."])

    # 14. Uproar: acorda quem estiver dormindo; acaba se ninguém mais está em alvoroço
    if field.room('uproar'):
        if not any((c.volatile.get('locked') or {}).get('kind') == 'uproar' for c in alive()):
            field.rooms['uproar'] = 0
            emit('info', combatants[0], ["O alvoroço acabou."])
        else:
            for combatant in alive():
                if combatant.status == 'sleep':
                    combatant.status, combatant.sleep_turns = '', 0
                    emit('info', combatant, [f"O alvoroço acordou {combatant.name}!"])

    # 15. Condições de lado, salas e terreno: contagem regressiva
    for key, side in field.sides.items():
        for name in ('reflect', 'light_screen', 'aurora_veil', 'mist', 'safeguard', 'tailwind',
                     'lucky_chant'):
            if side.get(name):
                side[name] -= 1
                if side[name] <= 0:
                    side.pop(name)
                    owner = combatants[0] if key == '1' else combatants[1]
                    emit('info', owner, [f"O {SIDE_LABELS[name]} do lado de {owner.name} acabou."])
    for name in ('trick_room', 'gravity', 'magic_room', 'wonder_room', 'mud_sport', 'water_sport',
                 'fairy_lock'):
        if field.rooms.get(name):
            field.rooms[name] -= 1
            if field.rooms[name] <= 0:
                field.rooms.pop(name)
                if name in ROOM_LABELS:
                    emit('info', combatants[0], [f"O efeito de {ROOM_LABELS[name]} acabou."])
    if field.terrain:
        field.terrain_turns -= 1
        if field.terrain_turns <= 0:
            emit('info', combatants[0], [TERRAIN_END[field.terrain]])
            field.terrain = ''

    # 16. Quem está em campo conta mais um turno (Fake Out só funciona no 1º)
    for combatant in combatants:
        combatant.volatile['turns_active'] = combatant.volatile.get('turns_active', 0) + 1
        roost = combatant.turn_flags.pop('roost_types', None)
        if roost:
            combatant.types = roost
        if combatant.volatile.get('sky_dropped'):
            other = opponent_of(combatant)
            dropping = other is not None and (other.volatile.get('charging') or {}).get(
                'move', {}).get('name') == 'sky-drop' and not other.is_fainted
            if not dropping:
                combatant.volatile.pop('sky_dropped')
                combatant.volatile.pop('invulnerable', None)


def status_damage(combatant):
    """Queimadura (1/16), veneno (1/8) e veneno grave (n/16, n cresce a cada turno)."""
    if combatant.is_fainted:
        return 0, ''
    if combatant.status == 'burn':
        return lose_hp(combatant, fraction(combatant, 16)), f"{combatant.name} sofreu com a queimadura!"
    if combatant.status == 'poison':
        return lose_hp(combatant, fraction(combatant, 8)), f"{combatant.name} sofreu com o veneno!"
    if combatant.status == 'toxic':
        turns = combatant.volatile.get('toxic_turns', 1)
        combatant.volatile['toxic_turns'] = min(15, turns + 1)
        damage = max(1, combatant.max_hp * turns // 16)
        return lose_hp(combatant, damage), f"{combatant.name} sofreu com o veneno grave!"
    return 0, ''


# Frases dos efeitos que viram "info" quando o pokemon entra (usado na tela)
__all__ = ['VOLATILE_LABELS', 'forced_move', 'forced_reason', 'clear_lock', 'move_restriction',
           'can_escape', 'can_act', 'entry_hazards', 'end_of_turn_effects', 'status_damage',
           'STATUS_INFLICTED']
