"""
Loop de batalha 1v1: jogador contra pokemon selvagem.

Peças deste arquivo:
- turn_order:        decide quem age primeiro (prioridade; empatou, velocidade; Trick Room inverte)
- choose_best_move:  IA simples: compara o dano esperado dos golpes com o valor
                     dos golpes de status (paralisar, confundir, Leech Seed, curar...)
- run_turn:          executa um turno completo: os dois agem (se puderem) e, no fim,
                     clima, Leech Seed, queimadura, veneno, Wish, Perish Song etc. (volatile.py)
- simulate_battle:   batalha automática até alguém desmaiar

Os detalhes de cada golpe ficam em damage.py (dano e fluxo) e status_moves.py (golpes de status
únicos). Efeitos que duram (confusão, Protect, golpes de 2 turnos...) ficam em volatile.py e o
clima/terreno/telas em field.py. A captura com pokébola fica em capture.py + services.throw_ball.
"""
import random

from .combatant import BattleMove
from .damage import SELF_TARGETS, STATUS_IMMUNE_TYPES, STATUS_INFLICTED, effective_stat, use_move
from .effects import has_type, is_grounded, status_blocked
from .field import Field
from .move_data import (CHARGE_MOVES, CONSECUTIVE_PROTECT, FIRST_TURN_MOVES, PIVOT_MOVES,
                        RECHARGE_MOVES, SELF_KO_MOVES, SEMI_INVULNERABLE_MOVES)
from .type_chart import get_stab, get_type_multiplier
from .variable_power import estimated_power
from .volatile import (can_act, clear_lock, end_of_turn_effects, forced_move, move_restriction)

# Golpe usado quando o pokemon não tem golpes ou acabou o PP de todos.
# Como no jogo oficial, quem usa perde 1/4 do HP máximo (ver damage.py).
STRUGGLE = BattleMove(name='struggle', type='normal', category='fisico',
                      power=50, accuracy=None)

MAX_TURNS = 100  # trava de segurança para a simulação nunca rodar para sempre


def turn_order(first, first_move, second, second_move, rng=random, field=None):
    """
    Devolve [(atacante, golpe, alvo), (atacante, golpe, alvo)] na ordem em que agem.
    Regra oficial: maior prioridade do golpe age antes; empatou, o mais rápido
    (velocidade com estágios, paralisia e Tailwind); com Trick Room, o mais LENTO;
    empatou de novo, sorteio 50/50.
    """
    a = (first, first_move, second)
    b = (second, second_move, first)

    if first_move.priority != second_move.priority:
        return [a, b] if first_move.priority > second_move.priority else [b, a]
    first_speed = effective_stat(first, 'speed', field=field)
    second_speed = effective_stat(second, 'speed', field=field)
    if first_speed != second_speed:
        faster_first = first_speed > second_speed
        if field is not None and field.room('trick_room'):
            faster_first = not faster_first
        return [a, b] if faster_first else [b, a]
    return [a, b] if rng.random() < 0.5 else [b, a]


# ---------- IA ----------

def expected_damage_score(attacker, defender, move, field=None):
    """
    Nota usada pela IA para comparar golpes (não é o dano real, só uma estimativa):
    poder x STAB x efetividade x chance de acertar x (ataque / defesa certos).
    """
    power = estimated_power(move)
    if not power or move.category == 'status':
        return 0
    if move.category == 'fisico':
        ratio = effective_stat(attacker, 'attack') / effective_stat(defender, 'defense')
    else:
        ratio = effective_stat(attacker, 'special-attack') / effective_stat(defender, 'special-defense')
    accuracy = 1.0 if move.accuracy is None else move.accuracy / 100
    hits = 3 if (move.max_hits or 1) > 1 else 1
    effectiveness = get_type_multiplier(move.type, defender.types)
    if move.type == 'ground' and field is not None and not is_grounded(defender, field) \
            and not has_type(defender, 'flying'):
        effectiveness = 0
    score = (power * hits * get_stab(move.type, attacker.types) * effectiveness * accuracy * ratio)
    name = move.name
    # Golpes com custo: vale menos (carrega 1 turno, recarrega, desmaia quem usa...)
    if name in CHARGE_MOVES or name in SEMI_INVULNERABLE_MOVES or name in RECHARGE_MOVES:
        score *= 0.6
    if name in SELF_KO_MOVES:
        score *= 0.3 if attacker.current_hp > attacker.max_hp / 4 else 1.2
    if name == 'focus-punch':
        score *= 0.5
    return score


# Quanto a IA "valoriza" cada golpe de status (na mesma escala do dano esperado)
STATUS_VALUE = {'sleep': 70, 'paralysis': 60, 'freeze': 60, 'toxic': 55, 'burn': 45, 'poison': 45}


def _would_fail(attacker, defender, move, field):
    """A IA evita golpes que com certeza falham agora."""
    name = move.name
    volatile = attacker.volatile
    if name in FIRST_TURN_MOVES and volatile.get('turns_active', 0) > 0:
        return True
    if name == 'dream-eater' and defender.status != 'sleep':
        return True
    if name in ('snore', 'sleep-talk') and attacker.status != 'sleep':
        return True
    if name in ('spit-up', 'swallow') and not volatile.get('stockpile'):
        return True
    if name in ('nightmare',) and defender.status != 'sleep':
        return True
    if name == 'leech-seed' and (has_type(defender, 'grass') or defender.volatile.get('leech_seed')):
        return True
    if name == 'yawn' and (defender.status or defender.volatile.get('yawn')):
        return True
    if move.ailment == 'confusion' and move.category == 'status' and defender.volatile.get('confusion'):
        return True
    if name in CONSECUTIVE_PROTECT and volatile.get('protect_count'):
        return True
    if name == 'substitute' and (volatile.get('substitute') or attacker.current_hp <= attacker.max_hp // 4):
        return True
    from .move_data import (ABILITY_MOVES_FAIL, DOUBLES_ONLY_MOVES, GENDER_MOVES_FAIL,
                            ITEM_MOVES_FAIL, SWITCH_ONLY_MOVES)
    if name in ITEM_MOVES_FAIL | ABILITY_MOVES_FAIL | GENDER_MOVES_FAIL | DOUBLES_ONLY_MOVES | SWITCH_ONLY_MOVES:
        return True
    return False


def status_move_score(attacker, defender, move, field=None):
    """
    Nota de um golpe de status. Regras simples, para a IA não repetir golpe inútil:
    - causar condição/confusão/Leech Seed só vale se o alvo ainda não tem e não é imune;
    - aumentar o próprio atributo vale enquanto o HP está alto e o aumento é pequeno;
    - baixar atributo do alvo vale pouco, e nada se já baixou bastante;
    - curar vale muito quando o HP está baixo; Substitute e telas valem um pouco.
    Golpes de fuga, troca e campo (Roar, Teleport, armadilhas...) valem 0.
    """
    accuracy = 1.0 if move.accuracy is None else move.accuracy / 100
    hp_ratio = attacker.current_hp / max(1, attacker.max_hp)
    score = 0
    name = move.name
    self_move = move.target in SELF_TARGETS
    foe_hp_ratio = defender.current_hp / max(1, defender.max_hp)

    healing = (move.healing > 0 and self_move) or name in ('rest', 'roost', 'moonlight', 'morning-sun',
                                                           'synthesis', 'shore-up', 'wish', 'swallow')
    if healing:
        score = 150 if hp_ratio < 0.4 else 0

    if move.ailment in STATUS_INFLICTED and not self_move:
        immune = any(t in STATUS_IMMUNE_TYPES[move.ailment] for t in defender.types if t)
        if not defender.status and not immune and not status_blocked(defender, move.ailment, field, attacker):
            score = max(score, STATUS_VALUE[move.ailment])
    if move.ailment == 'confusion' and not defender.volatile.get('confusion'):
        score = max(score, 40)
    if name == 'leech-seed':
        score = max(score, 50)
    if name == 'yawn' and not defender.status:
        score = max(score, 45)
    if name == 'substitute' and hp_ratio > 0.5:
        score = max(score, 30)
    if name in ('reflect', 'light-screen', 'aurora-veil', 'safeguard', 'mist') and field is not None \
            and not field.side(attacker).get(name.replace('-', '_')):
        score = max(score, 25)
    if name == 'curse' and has_type(attacker, 'ghost') and hp_ratio > 0.6 \
            and not defender.volatile.get('curse'):
        score = max(score, 40)
    if name == 'destiny-bond' and hp_ratio < 0.25:
        score = max(score, 35)
    if name == 'pain-split' and foe_hp_ratio - hp_ratio > 0.3:
        score = max(score, 60)
    if name in ('taunt', 'encore', 'disable', 'torment') and defender.volatile.get('last_move'):
        score = max(score, 15)

    for change in move.stat_changes:
        if self_move or change['change'] > 0:
            stage = attacker.stages.get(change['stat'], 0)
            if change['change'] > 0 and stage < 2 and hp_ratio > 0.6:
                score = max(score, 35)
        else:
            stage = defender.stages.get(change['stat'], 0)
            if stage > -2:
                score = max(score, 20)
    return score * accuracy


def choose_best_move(attacker, defender, rng=random, field=None):
    """
    IA simples: escolhe o golpe com a maior nota (dano esperado ou valor do status).
    Golpe obrigatório (carregando, recarregando, Outrage...) vem primeiro. Golpes sem PP ou
    bloqueados (Disable, Taunt...) ficam de fora. Sem nenhum golpe usável, usa Struggle.
    """
    forced = forced_move(attacker)
    if forced is not None:
        return forced
    moves = attacker.usable_moves(defender, field)
    if not moves:
        return STRUGGLE
    scores = []
    for move in moves:
        if _would_fail(attacker, defender, move, field):
            score = -1
        elif move.category == 'status':
            score = status_move_score(attacker, defender, move, field)
        else:
            score = expected_damage_score(attacker, defender, move, field)
        scores.append((score, move))
    best_score = max(score for score, _ in scores)
    if best_score <= 0:
        sensible = [m for score, m in scores if score == 0] or moves
        return rng.choice(sensible)
    return next(m for score, m in scores if score == best_score)


# ---------- turno ----------

def _event(kind, attacker, target, player, wild, hp_before, **extra):
    event = {
        'kind': kind,                      # 'move', 'cant_move', 'info' ou 'residual'
        'move': '',
        'hit': False,
        'damage': 0,
        'effectiveness': 1.0,
        'critical': False,
        'messages': [],
        'attacker': attacker.name,
        'attacker_is_player': attacker.side == 1 if attacker.side else attacker is player,  # lado 1
        'attacker_ref': attacker,          # o combatente em si (PvP: acha o participante certo)
        'target': target.name,
        'target_ref': target,
        'target_hp': target.current_hp,
        'target_fainted': target.is_fainted,
        'attacker_hp': attacker.current_hp,
        'hp_before': hp_before,                     # [HP lado 1, HP lado 2] antes do evento
        'hp_after': [player.current_hp, wild.current_hp],
    }
    event.update(extra)
    event['target_hp'] = target.current_hp
    event['target_fainted'] = target.is_fainted
    event['attacker_hp'] = attacker.current_hp
    return event


def _reset_turn(combatant):
    combatant.damage_taken = 0
    combatant.damage_taken_category = ''
    combatant.flinched = False
    combatant.has_moved = False
    combatant.protected = ''
    combatant.endured = False
    combatant.hit_by_foe = False
    combatant.stats_lowered = False
    combatant.stats_raised = False
    combatant.turn_flags = {}


START_OF_TURN = {
    'focus-punch': ('focus_punch', '{name} está se concentrando!'),
    'beak-blast': ('beak_blast', '{name} começou a esquentar o bico!'),
    'shell-trap': ('shell_trap', '{name} armou uma armadilha de casco!'),
}


def run_turn(player, player_move, wild, wild_move, rng=random, field=None):
    """
    Executa um turno. Quem desmaia antes de agir perde a vez.
    player_move=None: o jogador gastou o turno com outra coisa (ex.: jogou uma pokébola ou,
    no PvP, trocou de pokemon), então só o outro lado ataca. No PvP, wild_move=None também vale
    (o jogador do lado 2 trocou de pokemon).
    field: campo da batalha (clima, terreno, telas...); sem ele, usa um campo vazio.
    Se um golpe encerrar a batalha (Roar, Teleport...), field.outcome fica preenchido.
    PvP (field.pvp + field.switch_in): Roar/U-turn/Baton Pass... trocam o pokemon no meio do
    turno; quem entrou não age neste turno. Os que terminaram o turno em campo ficam em
    field.fighters = {1: combatente, 2: combatente} (o pvp.py usa para salvar).
    Devolve a lista de eventos (um dicionário por ação), útil para a tela.
    """
    field = field if field is not None else Field()
    field.outcome = None
    field.ion_deluge = False
    field.guards = {'1': set(), '2': set()}
    field.switch_requests = []
    if not player.side:
        player.side = 1
    if not wild.side:
        wild.side = 2
    for combatant in (player, wild):
        _reset_turn(combatant)
    # Quem está em campo em cada lado agora (no PvP pode mudar no meio do turno)
    fighters = {1: player, 2: wild}
    field.fighters = fighters

    def side_of(combatant):
        return 1 if combatant.side == 1 else 2

    def foe_of(combatant):
        return fighters[2 if side_of(combatant) == 1 else 1]

    # Golpe obrigatório (carregando, recarregando, Outrage...) passa por cima da escolha
    if player_move is not None:
        player_move = forced_move(player) or player_move
    if wild_move is not None:
        wild_move = forced_move(wild) or wild_move
    player.chosen_move = player_move
    wild.chosen_move = wild_move

    if player_move is None and wild_move is None:
        order = []   # PvP: os dois trocaram de pokemon
        player.has_moved = wild.has_moved = True
    elif player_move is None:
        order = [(wild, wild_move, player)]
        player.has_moved = True
    elif wild_move is None:
        order = [(player, player_move, wild)]
        wild.has_moved = True
    else:
        order = turn_order(player, player_move, wild, wild_move, rng, field)

    events = []
    state = {'hp': [player.current_hp, wild.current_hp]}

    def hp_now():
        return [fighters[1].current_hp, fighters[2].current_hp]

    def emit(kind, attacker, messages, damage=0, **extra):
        target = foe_of(attacker)
        event = _event(kind, attacker, target, fighters[1], fighters[2], state['hp'],
                       messages=list(messages), damage=damage, hit=bool(damage) or kind == 'move',
                       **extra)
        if kind == 'residual':
            event['target_hp'] = attacker.current_hp
            event['target_fainted'] = attacker.is_fainted
        events.append(event)
        state['hp'] = hp_now()

    def do_switches():
        """PvP: atende os pedidos de troca do golpe que acabou de sair (Roar, U-turn...)."""
        requests, field.switch_requests = field.switch_requests, []
        if field.switch_in is None:
            return
        for side, kind in requests:
            leaving = fighters[side]
            if leaving.is_fainted and kind != 'drag':
                continue   # U-turn que desmaiou o usuário (Rocky Helmet não existe aqui): não troca
            answer = field.switch_in(leaving, kind)
            if not answer:
                continue
            newcomer, notes = answer
            newcomer.side = side
            _reset_turn(newcomer)
            newcomer.has_moved = True   # quem entra no meio do turno não age neste turno
            fighters[side] = newcomer
            event = _event('switch', newcomer, foe_of(newcomer), fighters[1], fighters[2],
                           state['hp'], messages=list(notes), hit=True)
            event['switch_out'] = leaving
            event['switch_kind'] = kind
            events.append(event)
            state['hp'] = hp_now()

    # Começo do turno: Focus Punch, Beak Blast e Shell Trap avisam antes de todo mundo agir
    for attacker, move, _target in order:
        start = START_OF_TURN.get(move.name)
        if start and not forced_move(attacker):
            flag, text = start
            attacker.turn_flags[flag] = True
            emit('info', attacker, [text.format(name=attacker.name)])

    for attacker, move, _chosen_target in order:
        if fighters[side_of(attacker)] is not attacker:
            continue   # PvP: foi tirado de campo (Roar, Dragon Tail) antes de agir
        target = foe_of(attacker)   # se o outro lado trocou no meio do turno, acerta quem entrou
        if attacker.is_fainted or target.is_fainted:
            continue
        attacker.turn_flags['moves_last'] = target.has_moved
        if move.name == 'recharge':
            attacker.volatile.pop('recharge', None)
            attacker.has_moved = True
            emit('cant_move', attacker, [f"{attacker.name} precisa recarregar!"])
            continue
        if attacker.volatile.get('sky_dropped'):
            attacker.has_moved = True
            emit('cant_move', attacker, [f"{attacker.name} está preso no ar e não consegue agir!"])
            continue
        # Encore aplicado neste turno: troca o golpe escolhido pelo do Encore
        encore = attacker.volatile.get('encore')
        if encore and move.name != encore['move'] and not forced_move(attacker):
            move = next((m for m in attacker.moves if m.name == encore['move']), move)

        able, message = can_act(attacker, rng, move, field)
        if not able:
            clear_lock(attacker, target)
            attacker.has_moved = True
            self_hit = attacker.turn_flags.get('confusion_damage', 0)
            emit('residual' if self_hit else 'cant_move', attacker, [message], self_hit)
            if attacker.is_fainted:
                break
            continue
        if message:   # ex.: "acordou!", "descongelou!", "está confuso!" (antes do golpe)
            emit('info', attacker, [message])

        if not forced_move(attacker) and move.name != 'struggle':
            reason = move_restriction(attacker, move, target, field)
            if reason:
                attacker.has_moved = True
                emit('cant_move', attacker,
                     [f"{attacker.name} não pode usar {move.name.replace('-', ' ')}! {reason}"])
                continue

        result = use_move(attacker, target, move, rng, field)
        attacker.has_moved = True
        extra = {k: result[k] for k in ('move', 'hit', 'damage', 'effectiveness', 'critical')}
        before = state['hp']
        event = _event('move', attacker, target, fighters[1], fighters[2], before,
                       messages=result['messages'], **extra)
        event['move_used'] = move   # golpe que de fato foi usado (Encore pode ter trocado)
        events.append(event)
        state['hp'] = hp_now()
        if field.pvp and move.name in PIVOT_MOVES and result['hit'] and not result.get('failed') \
                and result['effectiveness'] != 0 and attacker.can_switch:
            field.switch_requests.append((side_of(attacker), 'pivot'))   # U-turn, Volt Switch...
        do_switches()
        if field.outcome or target.is_fainted or attacker.is_fainted:
            break

    # Fim do turno (clima, Leech Seed, veneno, Wish, Perish Song...). Se o selvagem desmaiou,
    # a batalha acabou e não tem fim de turno. No PvP o fim de turno sempre acontece (para quem
    # ficou de pé), porque o dono do que desmaiou ainda pode mandar outro.
    if not field.outcome and (field.pvp or not fighters[2].is_fainted):
        end_of_turn_effects([fighters[1], fighters[2]], field, rng, emit)
    field.turn += 1
    return events


def simulate_battle(player, wild, rng=random, max_turns=MAX_TURNS):
    """
    Batalha automática: os dois lados usam a IA até alguém desmaiar.
    Devolve {'winner': 'player' | 'wild' | None, 'turns': n, 'log': [eventos...]}.
    winner None significa que bateu o limite de turnos (empate) ou a batalha acabou sem
    vencedor (Roar, Teleport...).
    """
    log = []
    field = Field()
    player.side, wild.side = 1, 2
    for turn in range(1, max_turns + 1):
        player_move = choose_best_move(player, wild, rng, field)
        wild_move = choose_best_move(wild, player, rng, field)
        events = run_turn(player, player_move, wild, wild_move, rng, field)
        for event in events:
            event['turn'] = turn
        log.extend(events)

        if wild.is_fainted:
            return {'winner': 'player', 'turns': turn, 'log': log}
        if player.is_fainted:
            return {'winner': 'wild', 'turns': turn, 'log': log}
        if field.outcome:
            return {'winner': None, 'turns': turn, 'log': log}
    return {'winner': None, 'turns': max_turns, 'log': log}
