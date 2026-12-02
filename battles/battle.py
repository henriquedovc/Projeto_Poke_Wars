"""
Loop de batalha 1v1 (primeira versão): jogador contra pokemon selvagem.

Peças deste arquivo:
- turn_order:        decide quem ataca primeiro no turno (prioridade, depois velocidade)
- choose_best_move:  IA simples, escolhe o golpe que causa mais dano esperado
- run_turn:          executa um turno completo (os dois atacam, se ainda estiverem de pé)
- simulate_battle:   batalha automática até alguém desmaiar (base da "auto batalha")

Ainda NÃO existe nesta versão: PP gasto, efeitos de golpes de status,
troca de pokemon, captura com pokébola e XP.
"""
import random

from .combatant import BattleMove
from .damage import use_move
from .type_chart import get_stab, get_type_multiplier

# Golpe usado quando o pokemon não tem nenhum golpe equipado.
# (No jogo oficial, Struggle também tira vida de quem usa; aqui ainda não.)
STRUGGLE = BattleMove(name='struggle', type='normal', category='fisico',
                      power=50, accuracy=None)

MAX_TURNS = 100  # trava de segurança para a simulação nunca rodar para sempre


def turn_order(first, first_move, second, second_move, rng=random):
    """
    Devolve [(atacante, golpe, alvo), (atacante, golpe, alvo)] na ordem em que agem.
    Regra oficial: maior prioridade do golpe age antes; empatou, o mais rápido;
    empatou de novo, sorteio 50/50.
    """
    a = (first, first_move, second)
    b = (second, second_move, first)

    if first_move.priority != second_move.priority:
        return [a, b] if first_move.priority > second_move.priority else [b, a]
    if first.speed != second.speed:
        return [a, b] if first.speed > second.speed else [b, a]
    return [a, b] if rng.random() < 0.5 else [b, a]


def expected_damage_score(attacker, defender, move):
    """
    Nota usada pela IA para comparar golpes (não é o dano real, só uma estimativa):
    poder x STAB x efetividade x chance de acertar x (ataque / defesa certos).
    Golpes de status ou sem poder fixo valem 0.
    """
    if move.power is None or move.category == 'status':
        return 0
    if move.category == 'fisico':
        ratio = attacker.attack / defender.defense
    else:
        ratio = attacker.sp_attack / defender.sp_defense
    accuracy = 1.0 if move.accuracy is None else move.accuracy / 100
    return (move.power
            * get_stab(move.type, attacker.types)
            * get_type_multiplier(move.type, defender.types)
            * accuracy
            * ratio)


def choose_best_move(attacker, defender, rng=random):
    """
    IA simples: escolhe o golpe com maior dano esperado.
    Se nenhum golpe causa dano (só status), escolhe um ao acaso.
    Sem golpes, usa Struggle.
    """
    if not attacker.moves:
        return STRUGGLE
    scores = [(expected_damage_score(attacker, defender, m), m) for m in attacker.moves]
    best_score = max(score for score, _ in scores)
    if best_score == 0:
        return rng.choice(attacker.moves)
    return next(m for score, m in scores if score == best_score)


def run_turn(player, player_move, wild, wild_move, rng=random):
    """
    Executa um turno. Quem desmaia antes de agir perde a vez.
    Devolve a lista de eventos (um dicionário por golpe usado), útil para a tela.
    """
    events = []
    for attacker, move, target in turn_order(player, player_move, wild, wild_move, rng):
        if attacker.is_fainted:
            continue
        result = use_move(attacker, target, move, rng)
        result['attacker'] = attacker.name
        result['attacker_is_player'] = attacker is player   # 1o argumento = lado 1
        result['target'] = target.name
        result['target_hp'] = target.current_hp
        result['target_fainted'] = target.is_fainted
        events.append(result)
        if target.is_fainted:
            break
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
