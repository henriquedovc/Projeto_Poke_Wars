"""
Golpes de status com regra própria (a PokeAPI só diz "unique" ou nem descreve o efeito).

run(...) devolve:
    None  -> golpe comum: o damage.py aplica o efeito pelos dados (cura, condição, atributos)
    True  -> efeito aplicado aqui
    False -> o golpe falhou ("Mas falhou!")

Cada função recebe um Ctx (atacante, alvo, golpe, sorteio, campo, frases, resultado).
Regras oficiais da geração 9. Neste jogo não há troca voluntária de pokemon, itens segurados,
habilidades nem gênero: golpes que só fazem isso falham (listas em move_data.py).
Alguns golpes "chamam" outro golpe (Metronome, Sleep Talk, Copycat...): eles usam
field.move_lookup / field.random_move, que o services.py liga ao banco de dados.
"""
import math
from dataclasses import asdict, replace

from .effects import (MAX_STAGE, STAT_LABELS, change_stats, confuse, cure_status, effective_stat,
                      fraction, has_type, heal, inflict, is_grounded, lose_hp, status_blocked)
from .field import TERRAIN_START, WEATHER_START
from .move_data import (CAMOUFLAGE_TYPE, CONSECUTIVE_PROTECT, HAZARD_MOVES, NATURE_POWER,
                        NOT_CALLABLE, NOT_ENCORABLE, PROTECT_MOVES, ROOM_MOVES, SIDE_MOVES,
                        TERRAIN_MOVES, WEATHER_MOVES, CHARGE_MOVES, SEMI_INVULNERABLE_MOVES)
from .type_chart import TYPE_CHART, get_type_multiplier
from .volatile import can_escape, clear_lock

ALL_STATS = ['attack', 'defense', 'special-attack', 'special-defense', 'speed', 'accuracy', 'evasion']
ALL_TYPES = list(TYPE_CHART)


class Ctx:
    def __init__(self, attacker, defender, move, rng, field, result):
        self.attacker = attacker
        self.defender = defender
        self.move = move
        self.rng = rng
        self.field = field
        self.result = result
        self.messages = result['messages']

    def say(self, text):
        self.messages.append(text)


HANDLERS = {}


def handler(*names):
    def register(function):
        for name in names:
            HANDLERS[name] = function
        return function
    return register


def run(attacker, defender, move, rng, field, result):
    function = HANDLERS.get(move.name)
    if function is None:
        if move.name in WEATHER_MOVES:
            function = _weather
        elif move.name in TERRAIN_MOVES:
            function = _terrain
        elif move.name in SIDE_MOVES:
            function = _side_condition
        elif move.name in HAZARD_MOVES:
            function = _hazard
        elif move.name in ROOM_MOVES:
            function = _room
        else:
            return None
    return function(Ctx(attacker, defender, move, rng, field, result))


# ---------- proteção ----------

@handler(*CONSECUTIVE_PROTECT)
def _protect(ctx):
    """Protect e família: 1/3 de chance a menos a cada uso seguido com sucesso."""
    user = ctx.attacker
    count = user.volatile.get('protect_count', 0)
    if count and ctx.rng.random() >= 1 / (3 ** count):
        user.volatile.pop('protect_count', None)
        return False
    user.volatile['protect_count'] = count + 1
    if ctx.move.name == 'endure':
        user.endured = True
        ctx.say(f"{user.name} se preparou para aguentar!")
    else:
        user.protected = ctx.move.name
        ctx.say(f"{user.name} se protegeu!")
    return True


@handler('quick-guard', 'wide-guard', 'crafty-shield', 'mat-block')
def _guard(ctx):
    ctx.field.guards[str(ctx.attacker.side or 1)].add(ctx.move.name)
    label = ctx.move.name.replace('-', ' ').title()
    ctx.say(f"{label} protegeu o lado de {ctx.attacker.name}!")
    return True


# ---------- campo ----------

def _weather(ctx):
    weather = WEATHER_MOVES[ctx.move.name]
    if not ctx.field.set_weather(weather):
        return False
    ctx.say(WEATHER_START[weather])
    return True


def _terrain(ctx):
    terrain = TERRAIN_MOVES[ctx.move.name]
    if not ctx.field.set_terrain(terrain):
        return False
    ctx.say(TERRAIN_START[terrain])
    return True


def _side_condition(ctx):
    key, turns = SIDE_MOVES[ctx.move.name]
    side = ctx.field.side(ctx.attacker)
    if side.get(key):
        return False
    side[key] = turns
    label = ctx.move.name.replace('-', ' ').title()
    ctx.say(f"{label} protege o lado de {ctx.attacker.name}!")
    return True


def _hazard(ctx):
    key, max_layers = HAZARD_MOVES[ctx.move.name]
    side = ctx.field.foe_side(ctx.attacker)
    if side.get(key, 0) >= max_layers:
        return False
    side[key] = side.get(key, 0) + 1
    texts = {'spikes': 'Espinhos se espalharam', 'toxic_spikes': 'Espinhos venenosos se espalharam',
             'stealth_rock': 'Pedras pontudas flutuam', 'sticky_web': 'Uma teia pegajosa se espalhou'}
    ctx.say(f"{texts[key]} ao redor do lado do oponente!")
    return True


def _room(ctx):
    key = ROOM_MOVES[ctx.move.name]
    rooms = ctx.field.rooms
    if key == 'trick_room' and rooms.get(key):
        rooms.pop(key)
        ctx.say("As dimensões voltaram ao normal!")
        return True
    if rooms.get(key):
        return False
    rooms[key] = 5
    texts = {
        'trick_room': f"{ctx.attacker.name} distorceu as dimensões! Os mais lentos agem primeiro.",
        'gravity': "A gravidade ficou mais forte!",
        'magic_room': "Uma sala estranha anulou os itens!",
        'wonder_room': "Uma sala estranha trocou Defesa e Defesa Especial!",
        'mud_sport': "Os golpes elétricos ficaram mais fracos!",
        'water_sport': "Os golpes de fogo ficaram mais fracos!",
    }
    ctx.say(texts[key])
    if key == 'gravity':
        for combatant in (ctx.attacker, ctx.defender):
            volatile = combatant.volatile
            fell = volatile.pop('magnet_rise', None) or volatile.pop('telekinesis', None)
            if volatile.get('invulnerable') == 'fly':
                clear_lock(combatant, ctx.defender if combatant is ctx.attacker else ctx.attacker)
                fell = True
            if fell:
                ctx.say(f"{combatant.name} caiu por causa da gravidade!")
    return True


@handler('fairy-lock')
def _fairy_lock(ctx):
    if ctx.field.rooms.get('fairy_lock'):
        return False
    ctx.field.rooms['fairy_lock'] = 2
    ctx.say("Ninguém vai conseguir fugir no próximo turno!")
    return True


@handler('ion-deluge')
def _ion_deluge(ctx):
    ctx.field.ion_deluge = True
    ctx.say("Uma chuva de íons caiu sobre o campo!")
    return True


@handler('haze')
def _haze(ctx):
    ctx.attacker.stages = {}
    ctx.defender.stages = {}
    ctx.say("Os atributos de todos voltaram ao normal!")
    return True


@handler('perish-song')
def _perish_song(ctx):
    started = False
    for combatant in (ctx.attacker, ctx.defender):
        if 'perish' not in combatant.volatile and not combatant.is_fainted:
            combatant.volatile['perish'] = 4   # mostra 3 no fim deste turno
            started = True
    if not started:
        return False
    ctx.say("Quem ouviu a canção vai desmaiar em 3 turnos!")
    return True


@handler('defog')
def _defog(ctx):
    target, field = ctx.defender, ctx.field
    change_stats(target, [{'stat': 'evasion', 'change': -1}], ctx.messages, field, ctx.attacker)
    foe_side, my_side = field.side(target), field.side(ctx.attacker)
    for key in ('reflect', 'light_screen', 'aurora_veil', 'safeguard', 'mist'):
        foe_side.pop(key, None)
    for side in (foe_side, my_side):
        for key in ('spikes', 'toxic_spikes', 'stealth_rock', 'sticky_web'):
            side.pop(key, None)
    if field.terrain:
        field.terrain, field.terrain_turns = '', 0
    ctx.say("O vento levou as barreiras e armadilhas!")
    return True


@handler('court-change')
def _court_change(ctx):
    sides = ctx.field.sides
    sides['1'], sides['2'] = sides['2'], sides['1']
    ctx.say(f"{ctx.attacker.name} trocou os efeitos dos dois lados do campo!")
    return True


@handler('tidy-up')
def _tidy_up(ctx):
    for side in ctx.field.sides.values():
        for key in ('spikes', 'toxic_spikes', 'stealth_rock', 'sticky_web'):
            side.pop(key, None)
    for combatant in (ctx.attacker, ctx.defender):
        combatant.volatile.pop('substitute', None)
    ctx.say("Tudo foi arrumado!")
    change_stats(ctx.attacker, ctx.move.stat_changes, ctx.messages)
    return True


# ---------- condições voláteis no alvo ----------

@handler('leech-seed')
def _leech_seed(ctx):
    target = ctx.defender
    if has_type(target, 'grass') or target.volatile.get('leech_seed'):
        return False
    target.volatile['leech_seed'] = True
    ctx.say(f"{target.name} foi semeado!")
    return True


@handler('yawn')
def _yawn(ctx):
    target = ctx.defender
    if target.volatile.get('yawn') or status_blocked(target, 'sleep', ctx.field, ctx.attacker):
        return False
    target.volatile['yawn'] = 2
    ctx.say(f"{target.name} ficou com sono!")
    return True


@handler('nightmare')
def _nightmare(ctx):
    target = ctx.defender
    if target.status != 'sleep' or target.volatile.get('nightmare'):
        return False
    target.volatile['nightmare'] = True
    ctx.say(f"{target.name} começou a ter um pesadelo!")
    return True


@handler('curse')
def _curse(ctx):
    user, target = ctx.attacker, ctx.defender
    if has_type(user, 'ghost'):
        if target.volatile.get('curse') or target.is_fainted:
            return False
        lose_hp(user, max(1, user.max_hp // 2))
        target.volatile['curse'] = True
        ctx.say(f"{user.name} cortou o próprio HP e amaldiçoou {target.name}!")
        return True
    changes = [{'stat': 'speed', 'change': -1}, {'stat': 'attack', 'change': 1},
               {'stat': 'defense', 'change': 1}]
    return change_stats(user, changes, ctx.messages) or False


@handler('ingrain')
def _ingrain(ctx):
    user = ctx.attacker
    if user.volatile.get('ingrain'):
        return False
    user.volatile['ingrain'] = True
    user.volatile.pop('magnet_rise', None)
    user.volatile.pop('telekinesis', None)
    ctx.say(f"{user.name} criou raízes!")
    return True


@handler('aqua-ring')
def _aqua_ring(ctx):
    user = ctx.attacker
    if user.volatile.get('aqua_ring'):
        return False
    user.volatile['aqua_ring'] = True
    ctx.say(f"{user.name} se cercou de um véu de água!")
    return True


@handler('foresight', 'odor-sleuth', 'miracle-eye')
def _identify(ctx):
    key = 'miracle_eye' if ctx.move.name == 'miracle-eye' else 'foresight'
    ctx.defender.volatile[key] = True
    ctx.say(f"{ctx.attacker.name} identificou {ctx.defender.name}!")
    return True


def _timed(ctx, key, turns, text, already_fails=True):
    target = ctx.defender
    if already_fails and target.volatile.get(key):
        return False
    target.volatile[key] = turns
    ctx.say(text.format(name=target.name))
    return True


@handler('heal-block')
def _heal_block(ctx):
    return _timed(ctx, 'heal_block', 5, "{name} não pode mais se curar!")


@handler('embargo')
def _embargo(ctx):
    return _timed(ctx, 'embargo', 5, "{name} não pode mais usar itens!")


@handler('torment')
def _torment(ctx):
    if ctx.defender.volatile.get('torment'):
        return False
    ctx.defender.volatile['torment'] = True
    ctx.say(f"{ctx.defender.name} está sendo atormentado!")
    return True


@handler('taunt')
def _taunt(ctx):
    turns = 4 if ctx.defender.has_moved else 3   # o turno atual não conta se o alvo já agiu
    return _timed(ctx, 'taunt', turns, "{name} caiu na provocação!")


@handler('encore')
def _encore(ctx):
    target = ctx.defender
    last = target.volatile.get('last_move')
    if not last or last in NOT_ENCORABLE or target.volatile.get('encore'):
        return False
    known = next((m for m in target.moves if m.name == last), None)
    if known is None or target.pp_left(known) == 0:
        return False
    target.volatile['encore'] = {'move': last, 'turns': 3}
    ctx.say(f"{target.name} recebeu um Encore!")
    return True


@handler('disable')
def _disable(ctx):
    target = ctx.defender
    last = target.volatile.get('last_move')
    known = next((m for m in target.moves if m.name == last), None)
    if known is None or target.volatile.get('disable') or target.pp_left(known) == 0:
        return False
    target.volatile['disable'] = {'move': last, 'turns': 4}
    ctx.say(f"O {last.replace('-', ' ')} de {target.name} foi desativado!")
    return True


@handler('spite')
def _spite(ctx):
    target = ctx.defender
    last = target.volatile.get('last_move')
    known = next((m for m in target.moves if m.name == last), None)
    if known is None or not target.pp_left(known):
        return False
    cut = min(4, target.pp_left(known))
    key = str(known.move_id)
    target.pp_used[key] = target.pp_used.get(key, 0) + cut
    ctx.say(f"O {last.replace('-', ' ')} de {target.name} perdeu {cut} PP!")
    return True


@handler('imprison')
def _imprison(ctx):
    if ctx.attacker.volatile.get('imprison'):
        return False
    ctx.attacker.volatile['imprison'] = True
    ctx.say(f"{ctx.attacker.name} selou os golpes que o oponente tem em comum!")
    return True


@handler('telekinesis')
def _telekinesis(ctx):
    target = ctx.defender
    if (ctx.field.room('gravity') or target.volatile.get('ingrain') or target.volatile.get('grounded')
            or target.volatile.get('telekinesis')):
        return False
    target.volatile['telekinesis'] = 3
    ctx.say(f"{target.name} foi erguido no ar!")
    return True


@handler('magnet-rise')
def _magnet_rise(ctx):
    user = ctx.attacker
    if ctx.field.room('gravity') or user.volatile.get('ingrain') or user.volatile.get('magnet_rise'):
        return False
    user.volatile['magnet_rise'] = 5
    ctx.say(f"{user.name} levitou com eletromagnetismo!")
    return True


@handler('mean-look', 'block', 'spider-web')
def _mean_look(ctx):
    target = ctx.defender
    if target.volatile.get('no_escape'):
        return False
    target.volatile['no_escape'] = True
    ctx.say(f"{target.name} não consegue mais fugir!")
    return True


@handler('octolock')
def _octolock(ctx):
    target = ctx.defender
    if target.volatile.get('octolock'):
        return False
    target.volatile['octolock'] = True
    ctx.say(f"{target.name} foi preso pelo Octolock!")
    return True


@handler('tar-shot')
def _tar_shot(ctx):
    target = ctx.defender
    changed = change_stats(target, ctx.move.stat_changes, ctx.messages, ctx.field, ctx.attacker)
    if not target.volatile.get('tar_shot'):
        target.volatile['tar_shot'] = True
        ctx.say(f"{target.name} ficou fraco contra fogo!")
        return True
    return changed or False


@handler('swagger', 'flatter')
def _swagger(ctx):
    target = ctx.defender
    change_stats(target, ctx.move.stat_changes, ctx.messages, ctx.field, ctx.attacker)
    confuse(target, ctx.rng, ctx.messages, primary=True, field=ctx.field, source=ctx.attacker)
    return True


@handler('decorate')
def _decorate(ctx):
    return change_stats(ctx.defender, ctx.move.stat_changes, ctx.messages) or False


@handler('powder')
def _powder(ctx):
    ctx.defender.turn_flags['powder'] = True
    ctx.say(f"{ctx.defender.name} ficou coberto de pó explosivo!")
    return True


@handler('electrify')
def _electrify(ctx):
    ctx.defender.turn_flags['electrified'] = True
    ctx.say(f"O golpe de {ctx.defender.name} vai virar elétrico!")
    return True


@handler('magic-coat')
def _magic_coat(ctx):
    ctx.attacker.turn_flags['magic_coat'] = True
    ctx.say(f"{ctx.attacker.name} se cobriu com um véu mágico!")
    return True


@handler('snatch')
def _snatch(ctx):
    ctx.attacker.turn_flags['snatch'] = True
    ctx.say(f"{ctx.attacker.name} está esperando o oponente se fortalecer...")
    return True


# ---------- em si mesmo ----------

@handler('focus-energy')
def _focus_energy(ctx):
    if ctx.attacker.volatile.get('focus_energy'):
        return False
    ctx.attacker.volatile['focus_energy'] = True
    ctx.say(f"{ctx.attacker.name} está se concentrando!")
    return True


@handler('laser-focus')
def _laser_focus(ctx):
    ctx.attacker.volatile['laser_focus'] = 2
    ctx.say(f"{ctx.attacker.name} focou intensamente!")
    return True


@handler('lock-on', 'mind-reader')
def _lock_on(ctx):
    ctx.attacker.volatile['lock_on'] = 2
    ctx.say(f"{ctx.attacker.name} mirou em {ctx.defender.name}!")
    return True


@handler('substitute')
def _substitute(ctx):
    user = ctx.attacker
    cost = user.max_hp // 4
    if user.volatile.get('substitute'):
        ctx.say(f"{user.name} já tem um substituto!")
        return False
    if user.current_hp <= cost or cost == 0:
        ctx.say("Não tem HP suficiente para criar um substituto!")
        return False
    lose_hp(user, cost)
    user.volatile['substitute'] = cost
    ctx.say(f"{user.name} criou um substituto!")
    return True


@handler('destiny-bond')
def _destiny_bond(ctx):
    ctx.attacker.volatile['destiny_bond'] = True
    ctx.say(f"{ctx.attacker.name} quer levar o oponente junto!")
    return True


@handler('grudge')
def _grudge(ctx):
    ctx.attacker.volatile['grudge'] = True
    ctx.say(f"{ctx.attacker.name} guarda rancor!")
    return True


@handler('stockpile')
def _stockpile(ctx):
    user = ctx.attacker
    volatile = user.volatile
    if volatile.get('stockpile', 0) >= 3:
        return False
    volatile['stockpile'] = volatile.get('stockpile', 0) + 1
    ctx.say(f"{user.name} acumulou {volatile['stockpile']}!")
    for stat, key in (('defense', 'stockpile_def'), ('special-defense', 'stockpile_spd')):
        before = user.stages.get(stat, 0)
        change_stats(user, [{'stat': stat, 'change': 1}], ctx.messages)
        if user.stages.get(stat, 0) > before:
            volatile[key] = volatile.get(key, 0) + 1
    return True


@handler('swallow')
def _swallow(ctx):
    from .damage import _reset_stockpile
    user = ctx.attacker
    stock = user.volatile.get('stockpile', 0)
    if user.current_hp >= user.max_hp:
        return False
    divisor = {1: 4, 2: 2}.get(stock, 1)
    healed = heal(user, max(1, user.max_hp // divisor))
    ctx.say(f"{user.name} recuperou {healed} de HP!")
    _reset_stockpile(user, ctx.messages)
    return True


@handler('belly-drum')
def _belly_drum(ctx):
    user = ctx.attacker
    cost = user.max_hp // 2
    if user.current_hp <= cost or user.stages.get('attack', 0) >= MAX_STAGE:
        return False
    lose_hp(user, cost)
    user.stages['attack'] = MAX_STAGE
    user.stats_raised = True
    ctx.say(f"{user.name} cortou o próprio HP e maximizou o ataque!")
    return True


@handler('fillet-away', 'clangorous-soul')
def _hp_for_stats(ctx):
    user = ctx.attacker
    divisor = 2 if ctx.move.name == 'fillet-away' else 3
    cost = user.max_hp // divisor
    if user.current_hp <= cost:
        return False
    lose_hp(user, cost)
    ctx.say(f"{user.name} gastou HP para ficar mais forte!")
    change_stats(user, ctx.move.stat_changes, ctx.messages)
    return True


@handler('no-retreat')
def _no_retreat(ctx):
    user = ctx.attacker
    user.volatile['no_retreat'] = True
    change_stats(user, ctx.move.stat_changes, ctx.messages)
    ctx.say(f"{user.name} não vai mais fugir!")
    return True


@handler('autotomize')
def _autotomize(ctx):
    user = ctx.attacker
    changed = change_stats(user, ctx.move.stat_changes, ctx.messages)
    if changed and user.weight:
        user.volatile['weight_loss'] = user.volatile.get('weight_loss', 0) + 100
        user.weight = max(0.1, user.weight - 100)
        ctx.say(f"{user.name} ficou mais leve!")
    return changed or False


@handler('charge')
def _charge(ctx):
    ctx.attacker.volatile['charge'] = True
    ctx.say(f"{ctx.attacker.name} começou a carregar energia!")
    change_stats(ctx.attacker, ctx.move.stat_changes, ctx.messages)
    return True


@handler('defense-curl')
def _defense_curl(ctx):
    ctx.attacker.volatile['defense_curl'] = True
    return change_stats(ctx.attacker, ctx.move.stat_changes, ctx.messages) or True


@handler('minimize')
def _minimize(ctx):
    ctx.attacker.volatile['minimize'] = True
    return change_stats(ctx.attacker, ctx.move.stat_changes, ctx.messages) or True


@handler('acupressure')
def _acupressure(ctx):
    user = ctx.attacker
    options = [s for s in ALL_STATS if user.stages.get(s, 0) < MAX_STAGE]
    if not options:
        return False
    stat = ctx.rng.choice(options)
    change_stats(user, [{'stat': stat, 'change': 2}], ctx.messages)
    return True


@handler('psych-up')
def _psych_up(ctx):
    ctx.attacker.stages = dict(ctx.defender.stages)
    if ctx.defender.volatile.get('focus_energy'):
        ctx.attacker.volatile['focus_energy'] = True
    ctx.say(f"{ctx.attacker.name} copiou as mudanças de atributo de {ctx.defender.name}!")
    return True


@handler('heart-swap')
def _heart_swap(ctx):
    a, b = ctx.attacker, ctx.defender
    a.stages, b.stages = dict(b.stages), dict(a.stages)
    ctx.say(f"{a.name} trocou as mudanças de atributo com {b.name}!")
    return True


@handler('power-swap', 'guard-swap')
def _stat_swap(ctx):
    stats = ('attack', 'special-attack') if ctx.move.name == 'power-swap' else ('defense', 'special-defense')
    a, b = ctx.attacker, ctx.defender
    for stat in stats:
        a_value, b_value = a.stages.get(stat, 0), b.stages.get(stat, 0)
        a.stages[stat], b.stages[stat] = b_value, a_value
    ctx.say(f"{a.name} trocou mudanças de atributo com {b.name}!")
    return True


def _set_raw_stats(combatant, values):
    stats = dict(combatant.volatile.get('stats') or {})
    for attr, value in values.items():
        setattr(combatant, attr, value)
        stats[attr] = value
    combatant.volatile['stats'] = stats


@handler('speed-swap')
def _speed_swap(ctx):
    a, b = ctx.attacker, ctx.defender
    a_speed, b_speed = a.speed, b.speed
    _set_raw_stats(a, {'speed': b_speed})
    _set_raw_stats(b, {'speed': a_speed})
    ctx.say(f"{a.name} trocou a velocidade com {b.name}!")
    return True


@handler('power-split', 'guard-split')
def _split(ctx):
    attrs = ('attack', 'sp_attack') if ctx.move.name == 'power-split' else ('defense', 'sp_defense')
    a, b = ctx.attacker, ctx.defender
    averages = {attr: (getattr(a, attr) + getattr(b, attr)) // 2 for attr in attrs}
    _set_raw_stats(a, averages)
    _set_raw_stats(b, averages)
    ctx.say(f"{a.name} dividiu a força com {b.name}!")
    return True


@handler('power-trick')
def _power_trick(ctx):
    user = ctx.attacker
    _set_raw_stats(user, {'attack': user.defense, 'defense': user.attack})
    ctx.say(f"{user.name} trocou ataque e defesa!")
    return True


@handler('topsy-turvy')
def _topsy_turvy(ctx):
    target = ctx.defender
    if not any(target.stages.values()):
        return False
    target.stages = {stat: -value for stat, value in target.stages.items() if value}
    ctx.say(f"As mudanças de atributo de {target.name} se inverteram!")
    return True


@handler('pain-split')
def _pain_split(ctx):
    a, b = ctx.attacker, ctx.defender
    average = (a.current_hp + b.current_hp) // 2
    a.current_hp = min(a.max_hp, average)
    b.current_hp = min(b.max_hp, average)
    ctx.say("Os dois dividiram o HP!")
    return True


# ---------- cura ----------

@handler('rest')
def _rest(ctx):
    user = ctx.attacker
    if user.current_hp >= user.max_hp or user.status == 'sleep':
        return False
    if status_blocked(user, 'sleep', ctx.field) in ('electric', 'misty', 'uproar'):
        return False
    user.current_hp = user.max_hp
    cure_status(user)
    user.status, user.sleep_turns = 'sleep', 2
    ctx.say(f"{user.name} dormiu e recuperou toda a energia!")
    return True


@handler('moonlight', 'morning-sun', 'synthesis', 'shore-up')
def _weather_heal(ctx):
    user, weather = ctx.attacker, ctx.field.weather
    if ctx.move.name == 'shore-up':
        numerator, denominator = (2, 3) if weather == 'sand' else (1, 2)
    elif weather == 'sun':
        numerator, denominator = 2, 3
    elif weather:
        numerator, denominator = 1, 4
    else:
        numerator, denominator = 1, 2
    healed = heal(user, max(1, user.max_hp * numerator // denominator))
    if not healed:
        ctx.say(f"O HP de {user.name} já está cheio!")
        return True
    ctx.say(f"{user.name} recuperou {healed} de HP!")
    return True


@handler('roost')
def _roost(ctx):
    user = ctx.attacker
    healed = heal(user, max(1, user.max_hp // 2))
    if not healed:
        ctx.say(f"O HP de {user.name} já está cheio!")
        return True
    ctx.say(f"{user.name} pousou e recuperou {healed} de HP!")
    if has_type(user, 'flying'):
        user.turn_flags['roost_types'] = list(user.types)
        remaining = [t for t in user.types if t and t != 'flying']
        user.types = remaining or ['normal']
    return True


@handler('heal-pulse', 'floral-healing')
def _heal_target(ctx):
    target = ctx.defender
    healed = heal(target, max(1, target.max_hp // 2))
    if not healed:
        return False
    ctx.say(f"{target.name} recuperou {healed} de HP!")
    return True


@handler('wish')
def _wish(ctx):
    side = ctx.field.side(ctx.attacker)
    if side.get('wish'):
        return False
    side['wish'] = {'turns': 2, 'hp': max(1, ctx.attacker.max_hp // 2)}
    ctx.say(f"{ctx.attacker.name} fez um desejo!")
    return True


@handler('refresh')
def _refresh(ctx):
    user = ctx.attacker
    if user.status not in ('burn', 'poison', 'toxic', 'paralysis'):
        return False
    cure_status(user)
    ctx.say(f"{user.name} se curou da condição!")
    return True


@handler('heal-bell', 'aromatherapy')
def _heal_bell(ctx):
    user = ctx.attacker
    if not user.status:
        return False
    cure_status(user)
    ctx.say(f"{user.name} se curou da condição!")
    return True


@handler('jungle-healing', 'lunar-blessing', 'take-heart')
def _heal_and_cure(ctx):
    user = ctx.attacker
    did = False
    if ctx.move.healing:
        healed = heal(user, max(1, user.max_hp * ctx.move.healing // 100))
        if healed:
            ctx.say(f"{user.name} recuperou {healed} de HP!")
            did = True
    if ctx.move.stat_changes:
        did = change_stats(user, ctx.move.stat_changes, ctx.messages) or did
    if user.status:
        cure_status(user)
        ctx.say(f"{user.name} se curou da condição!")
        did = True
    return did or False


@handler('purify')
def _purify(ctx):
    target, user = ctx.defender, ctx.attacker
    if not target.status:
        return False
    cure_status(target)
    ctx.say(f"{target.name} se curou da condição!")
    healed = heal(user, max(1, user.max_hp // 2))
    if healed:
        ctx.say(f"{user.name} recuperou {healed} de HP!")
    return True


@handler('psycho-shift')
def _psycho_shift(ctx):
    user, target = ctx.attacker, ctx.defender
    if not user.status or status_blocked(target, user.status, ctx.field, user):
        return False
    status = user.status
    inflict(target, status, ctx.rng, ctx.messages, primary=True, field=ctx.field, source=user)
    cure_status(user)
    ctx.say(f"{user.name} passou a condição para {target.name}!")
    return True


@handler('strength-sap')
def _strength_sap(ctx):
    user, target = ctx.attacker, ctx.defender
    if target.stages.get('attack', 0) <= -MAX_STAGE:
        return False
    amount = effective_stat(target, 'attack', field=ctx.field)
    change_stats(target, [{'stat': 'attack', 'change': -1}], ctx.messages, ctx.field, user)
    healed = heal(user, amount)
    if healed:
        ctx.say(f"{user.name} absorveu a força e recuperou {healed} de HP!")
    return True


# ---------- quem usa desmaia ----------

@handler('memento')
def _memento(ctx):
    user = ctx.attacker
    change_stats(ctx.defender, [{'stat': 'attack', 'change': -2}, {'stat': 'special-attack', 'change': -2}],
                 ctx.messages, ctx.field, user)
    user.current_hp = 0
    ctx.say(f"{user.name} se sacrificou!")
    return True


@handler('healing-wish', 'lunar-dance')
def _healing_wish(ctx):
    user = ctx.attacker
    user.current_hp = 0
    ctx.field.side(user)['healing_wish'] = True
    ctx.say(f"{user.name} se sacrificou para curar o próximo da equipe!")
    return True


# ---------- sair da batalha ----------

@handler('roar', 'whirlwind')
def _roar(ctx):
    target = ctx.defender
    if target.volatile.get('ingrain'):
        return False
    if ctx.field.pvp:
        # PvP: o alvo volta e entra um aleatório da equipe dele (falha se não houver ninguém)
        if not target.can_switch:
            return False
        ctx.field.switch_requests.append((target.side, 'drag'))
        ctx.say(f"{target.name} foi soprado para longe!")
        return True
    # Numa batalha contra selvagem, Roar/Whirlwind encerram a batalha (regra oficial).
    ctx.field.outcome = {'status': 'ended', 'message': f"{target.name} foi soprado para longe!"}
    ctx.say(f"{target.name} foi soprado para longe! A batalha acabou.")
    return True


@handler('teleport')
def _teleport(ctx):
    user = ctx.attacker
    if ctx.field.pvp:
        # PvP (regra da geração 8+): Teleport troca com o próximo da equipe
        if not user.can_switch:
            return False
        ctx.field.switch_requests.append((user.side, 'pivot'))
        ctx.say(f"{user.name} se teletransportou de volta!")
        return True
    able, _ = can_escape(user, ctx.field)
    if not able:
        return False
    # Sem troca de pokemon na batalha selvagem, Teleport foge da batalha selvagem (regra até a geração 7).
    if user.side == 1:
        ctx.field.outcome = {'status': 'fled', 'message': f"{user.name} se teletransportou para longe!"}
    else:
        ctx.field.outcome = {'status': 'ended', 'message': f"O {user.name} selvagem fugiu!"}
    ctx.say(f"{user.name} se teletransportou para longe!")
    return True


@handler('baton-pass')
def _baton_pass(ctx):
    # Só chega aqui no PvP com alguém para entrar (damage._pre_fail barra o resto).
    # Quem entra herda os estágios e alguns efeitos (pvp.py -> BATON_PASS_KEYS).
    ctx.field.switch_requests.append((ctx.attacker.side, 'baton'))
    ctx.say(f"{ctx.attacker.name} passou o bastão!")
    return True


@handler('shed-tail')
def _shed_tail(ctx):
    # Geração 9: gasta metade do HP, cria um substituto e troca; quem entra fica com o substituto.
    user = ctx.attacker
    cost = (user.max_hp + 1) // 2
    if user.volatile.get('substitute'):
        ctx.say(f"{user.name} já tem um substituto!")
        return False
    if user.current_hp <= cost:
        ctx.say("Não tem HP suficiente para criar um substituto!")
        return False
    lose_hp(user, cost)
    user.volatile['substitute'] = user.max_hp // 4   # HP do substituto (1/4, como o Substitute)
    ctx.field.switch_requests.append((user.side, 'shed_tail'))
    ctx.say(f"{user.name} soltou a cauda e criou um substituto!")
    return True


@handler('splash')
def _splash(ctx):
    ctx.say("Mas nada aconteceu!")
    return True


# ---------- tipos ----------

def _set_types(combatant, types):
    combatant.types = list(types)
    combatant.volatile['types'] = list(types)


@handler('conversion')
def _conversion(ctx):
    user = ctx.attacker
    if not user.moves:
        return False
    new_type = user.moves[0].type
    if [t for t in user.types if t] == [new_type]:
        return False
    _set_types(user, [new_type])
    ctx.say(f"{user.name} virou do tipo {new_type}!")
    return True


@handler('conversion-2')
def _conversion_2(ctx):
    user, target = ctx.attacker, ctx.defender
    last = target.volatile.get('last_move')
    known = next((m for m in target.moves if m.name == last), None)
    if known is None:
        return False
    options = [t for t in ALL_TYPES if get_type_multiplier(known.type, [t]) < 1
               and [x for x in user.types if x] != [t]]
    if not options:
        return False
    new_type = ctx.rng.choice(options)
    _set_types(user, [new_type])
    ctx.say(f"{user.name} virou do tipo {new_type}!")
    return True


@handler('reflect-type')
def _reflect_type(ctx):
    target_types = [t for t in ctx.defender.types if t]
    if not target_types or target_types == [t for t in ctx.attacker.types if t]:
        return False
    _set_types(ctx.attacker, target_types)
    ctx.say(f"{ctx.attacker.name} copiou o tipo de {ctx.defender.name}!")
    return True


@handler('soak')
def _soak(ctx):
    target = ctx.defender
    if [t for t in target.types if t] == ['water']:
        return False
    _set_types(target, ['water'])
    ctx.say(f"{target.name} virou do tipo água!")
    return True


@handler('forests-curse', 'trick-or-treat')
def _add_type(ctx):
    new_type = 'grass' if ctx.move.name == 'forests-curse' else 'ghost'
    target = ctx.defender
    current = [t for t in target.types if t]
    if new_type in current:
        return False
    _set_types(target, current + [new_type])
    ctx.say(f"{target.name} ganhou o tipo {new_type}!")
    return True


@handler('camouflage')
def _camouflage(ctx):
    new_type = CAMOUFLAGE_TYPE[ctx.field.terrain]
    if [t for t in ctx.attacker.types if t] == [new_type]:
        return False
    _set_types(ctx.attacker, [new_type])
    ctx.say(f"{ctx.attacker.name} virou do tipo {new_type}!")
    return True


@handler('flower-shield', 'rototiller')
def _grass_boost(ctx):
    did = False
    for combatant in (ctx.attacker, ctx.defender):
        if not has_type(combatant, 'grass'):
            continue
        if ctx.move.name == 'flower-shield':
            changes = [{'stat': 'defense', 'change': 1}]
        else:
            if not is_grounded(combatant, ctx.field):
                continue
            changes = [{'stat': 'attack', 'change': 1}, {'stat': 'special-attack', 'change': 1}]
        did = change_stats(combatant, changes, ctx.messages) or did
    return did or False


# ---------- copiar e chamar outros golpes ----------

def _call(ctx, move, text=None, **flags):
    """Usa outro golpe no lugar deste (Metronome, Sleep Talk, Copycat...)."""
    from .damage import use_move   # import aqui dentro: damage.py importa este arquivo
    if move is None:
        return False
    ctx.say(text or f"Virou {move.name.replace('-', ' ')}!")
    for key, value in flags.items():
        ctx.attacker.turn_flags[key] = value
    called = use_move(ctx.attacker, ctx.defender, move, ctx.rng, ctx.field, called=True)
    for key in flags:
        ctx.attacker.turn_flags.pop(key, None)
    ctx.messages.extend(called['messages'])
    for key in ('hit', 'damage', 'effectiveness', 'critical', 'charging'):
        ctx.result[key] = called[key]
    ctx.result['called'] = called['move']
    return True


def _lookup(ctx, name):
    if not name or name in NOT_CALLABLE or ctx.field.move_lookup is None:
        return None
    return ctx.field.move_lookup(name)


@handler('metronome')
def _metronome(ctx):
    if ctx.field.random_move is None:
        return False
    return _call(ctx, ctx.field.random_move())


@handler('nature-power')
def _nature_power(ctx):
    name = NATURE_POWER[ctx.field.terrain]
    if ctx.field.move_lookup is None:
        return False
    return _call(ctx, ctx.field.move_lookup(name))


@handler('copycat')
def _copycat(ctx):
    return _call(ctx, _lookup(ctx, ctx.attacker.turn_flags.get('field_last_move')))


@handler('mirror-move')
def _mirror_move(ctx):
    return _call(ctx, _lookup(ctx, ctx.defender.volatile.get('last_move')))


@handler('sleep-talk')
def _sleep_talk(ctx):
    options = [m for m in ctx.attacker.moves if m.name not in NOT_CALLABLE
               and m.name not in CHARGE_MOVES and m.name not in SEMI_INVULNERABLE_MOVES
               and m.name not in ('uproar', 'bide')]
    if not options:
        return False
    return _call(ctx, replace(ctx.rng.choice(options)))


@handler('me-first')
def _me_first(ctx):
    chosen = ctx.defender.chosen_move
    if chosen is None or chosen.category == 'status' or chosen.name in NOT_CALLABLE:
        return False
    return _call(ctx, replace(chosen, move_id=None), me_first=True)


@handler('assist')
def _assist(ctx):
    # Assist usa um golpe de outro pokemon da equipe; a ficha de batalha não tem os golpes
    # da equipe, então falha (como quando não há equipe, ex.: pokemon selvagem).
    return False


@handler('instruct')
def _instruct(ctx):
    from .damage import use_move
    target = ctx.defender
    last = target.volatile.get('last_move')
    known = next((m for m in target.moves if m.name == last), None)
    if (known is None or last in NOT_CALLABLE or last in CHARGE_MOVES or last in SEMI_INVULNERABLE_MOVES
            or target.pp_left(known) == 0 or target.volatile.get('locked') or target.is_fainted):
        return False
    ctx.say(f"{target.name} seguiu a instrução e usou {last.replace('-', ' ')} de novo!")
    again = use_move(target, ctx.attacker, known, ctx.rng, ctx.field)
    ctx.messages.extend(again['messages'])
    return True


@handler('mimic', 'sketch')
def _mimic(ctx):
    user, target = ctx.attacker, ctx.defender
    last = target.volatile.get('last_move')
    known = next((m for m in target.moves if m.name == last), None)
    if known is None or last in NOT_CALLABLE or last == 'struggle' \
            or any(m.name == last for m in user.moves):
        return False
    index = next((i for i, m in enumerate(user.moves) if m.name == ctx.move.name), None)
    if index is None:
        return False
    copy = replace(known)
    user.moves[index] = copy
    slots = dict(user.volatile.get('move_slots') or {})
    slots[str(index)] = asdict(copy)
    user.volatile['move_slots'] = slots
    ctx.say(f"{user.name} aprendeu {last.replace('-', ' ')}!")
    return True


@handler('transform')
def _transform(ctx):
    user, target = ctx.attacker, ctx.defender
    if user.volatile.get('transform') or target.volatile.get('transform') \
            or target.volatile.get('substitute'):
        return False
    moves = [asdict(replace(m, pp=5)) for m in target.moves]
    user.volatile['transform'] = {
        'types': [t for t in target.types if t],
        'stats': {attr: getattr(target, attr) for attr in ('attack', 'defense', 'sp_attack',
                                                           'sp_defense', 'speed')},
        'moves': moves,
        'weight': target.weight,
    }
    user.volatile.pop('move_slots', None)
    user.stages = dict(target.stages)
    from .combatant import apply_volatile_overrides
    apply_volatile_overrides(user)
    # PP do Transform: 5 em cada golpe copiado (zera o que foi gasto nos golpes de mesmo id)
    for move in user.moves:
        if move.move_id is not None:
            user.pp_used.pop(str(move.move_id), None)
    ctx.say(f"{user.name} se transformou em {target.name}!")
    return True


# Rótulos de atributos usados em frases (reexportado para quem precisar)
__all__ = ['run', 'HANDLERS', 'STAT_LABELS']
