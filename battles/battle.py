"""
Loop de batalha 1v1: jogador contra pokemon selvagem.

Peças deste arquivo:
- turn_order:        decide quem ataca primeiro no turno (prioridade, depois velocidade)
- choose_best_move:  IA simples: compara o dano esperado dos golpes com o valor
                     dos golpes de status (paralisar, baixar ataque, curar...)
- run_turn:          executa um turno completo: os dois agem (se puderem) e, no fim,
                     queimadura e veneno tiram HP
- simulate_battle:   batalha automática até alguém desmaiar (base da "auto batalha")

Os detalhes de cada golpe (dano, PP, efeitos) ficam em damage.py.
A captura com pokébola fica em capture.py + services.throw_ball.
Ainda NÃO existe: troca de pokemon, confusão e outros
efeitos "voláteis" (Leech Seed, Protect, golpes de 2 turnos...).
"""
import random

from .combatant import BattleMove
from .damage import (SELF_TARGETS, STATUS_IMMUNE_TYPES, STATUS_INFLICTED, can_act,
                     effective_stat, end_of_turn, use_move)
from .type_chart import get_stab, get_type_multiplier
from .variable_power import estimated_power

# Golpe usado quando o pokemon não tem golpes ou acabou o PP de todos.
# Como no jogo oficial, quem usa perde 1/4 do HP máximo (ver damage.py).
STRUGGLE = BattleMove(name='struggle', type='normal', category='fisico',
                      power=50, accuracy=None)

MAX_TURNS = 100  # trava de segurança para a simulação nunca rodar para sempre


def turn_order(first, first_move, second, second_move, rng=random):
    """
    Devolve [(atacante, golpe, alvo), (atacante, golpe, alvo)] na ordem em que agem.
    Regra oficial: maior prioridade do golpe age antes; empatou, o mais rápido
    (velocidade com estágios e paralisia); empatou de novo, sorteio 50/50.
    """
    a = (first, first_move, second)
    b = (second, second_move, first)

    if first_move.priority != second_move.priority:
        return [a, b] if first_move.priority > second_move.priority else [b, a]
    first_speed, second_speed = effective_stat(first, 'speed'), effective_stat(second, 'speed')
    if first_speed != second_speed:
        return [a, b] if first_speed > second_speed else [b, a]
    return [a, b] if rng.random() < 0.5 else [b, a]


def expected_damage_score(attacker, defender, move):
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
    return (power * hits
            * get_stab(move.type, attacker.types)
            * get_type_multiplier(move.type, defender.types)
            * accuracy
            * ratio)


# Quanto a IA "valoriza" cada golpe de status (na mesma escala do dano esperado)
STATUS_VALUE = {'sleep': 70, 'paralysis': 60, 'freeze': 60, 'burn': 45, 'poison': 45}


def status_move_score(attacker, defender, move):
    """
    Nota de um golpe de status. Regras simples, para a IA não repetir golpe inútil:
    - causar condição só vale se o alvo está sem condição e não é imune;
    - aumentar o próprio atributo vale enquanto o HP está alto e o aumento é pequeno;
    - baixar atributo do alvo vale pouco, e nada se já baixou bastante;
    - curar vale muito quando o HP está baixo.
    """
    accuracy = 1.0 if move.accuracy is None else move.accuracy / 100
    hp_ratio = attacker.current_hp / max(1, attacker.max_hp)
    score = 0
    self_move = move.target in SELF_TARGETS

    if move.healing or move.name == 'rest':
        score = 150 if hp_ratio < 0.4 else 0

    if move.ailment in STATUS_INFLICTED and not self_move:
        immune = any(t in STATUS_IMMUNE_TYPES[move.ailment] for t in defender.types if t)
        if not defender.status and not immune:
            score = max(score, STATUS_VALUE[move.ailment])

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


def choose_best_move(attacker, defender, rng=random):
    """
    IA simples: escolhe o golpe com a maior nota (dano esperado ou valor do status).
    Golpes sem PP ficam de fora. Sem nenhum golpe usável, usa Struggle.
    """
    moves = attacker.usable_moves()
    if not moves:
        return STRUGGLE
    scores = []
    for move in moves:
        if move.category == 'status':
            scores.append((status_move_score(attacker, defender, move), move))
        else:
            scores.append((expected_damage_score(attacker, defender, move), move))
    best_score = max(score for score, _ in scores)
    if best_score == 0:
        return rng.choice(moves)
    return next(m for score, m in scores if score == best_score)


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
        'attacker_is_player': attacker is player,   # 1o argumento = lado 1
        'target': target.name,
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


def run_turn(player, player_move, wild, wild_move, rng=random):
    """
    Executa um turno. Quem desmaia antes de agir perde a vez.
    player_move=None: o jogador gastou o turno com outra coisa (ex.: jogou uma pokébola),
    então só o selvagem ataca.
    Devolve a lista de eventos (um dicionário por ação), útil para a tela.
    """
    for combatant in (player, wild):
        combatant.damage_taken = 0
        combatant.damage_taken_category = ''
        combatant.flinched = False

    if player_move is None:
        order = [(wild, wild_move, player)]
    else:
        order = turn_order(player, player_move, wild, wild_move, rng)

    events = []
    for attacker, move, target in order:
        if attacker.is_fainted or target.is_fainted:
            continue
        hp_before = [player.current_hp, wild.current_hp]
        able, message = can_act(attacker, rng)
        if not able:
            events.append(_event('cant_move', attacker, target, player, wild, hp_before,
                                 messages=[message]))
            continue
        if message:   # ex.: "acordou!", "descongelou!" (aparece antes do golpe)
            events.append(_event('info', attacker, target, player, wild, hp_before,
                                 messages=[message]))
        result = use_move(attacker, target, move, rng)
        events.append(_event('move', attacker, target, player, wild, hp_before, **result))
        if target.is_fainted or attacker.is_fainted:
            break

    # Fim do turno: queimadura e veneno
    for combatant, other in ((player, wild), (wild, player)):
        if player.is_fainted or wild.is_fainted:
            break
        hp_before = [player.current_hp, wild.current_hp]
        damage, message = end_of_turn(combatant)
        if damage:
            events.append(_event('residual', combatant, combatant, player, wild, hp_before,
                                 hit=True, damage=damage, messages=[message]))
    return events


def simulate_battle(player, wild, rng=random, max_turns=MAX_TURNS):
    """
    Batalha automática: os dois lados usam a IA até alguém desmaiar.
    Devolve {'winner': 'player' | 'wild' | None, 'turns': n, 'log': [eventos...]}.
    winner None significa que bateu o limite de turnos (empate).
    """
    log = []
    for turn in range(1, max_turns + 1):
        player_move = choose_best_move(player, wild, rng)
        wild_move = choose_best_move(wild, player, rng)
        events = run_turn(player, player_move, wild, wild_move, rng)
        for event in events:
            event['turn'] = turn
        log.extend(events)

        if wild.is_fainted:
            return {'winner': 'player', 'turns': turn, 'log': log}
        if player.is_fainted:
            return {'winner': 'wild', 'turns': turn, 'log': log}
    return {'winner': None, 'turns': max_turns, 'log': log}
