"""
Regras de negócio da batalha salva no banco (camada entre as views e os models).

Fluxo de uma batalha contra selvagem:
    1. start_wild_battle(...)        -> cria Battle + 2 participantes
    2. choose_move(battle, perfil, move)
         - grava o golpe escolhido pelo jogador
         - a IA escolhe o golpe do selvagem
         - quando todos escolheram, resolve o turno (resolve_turn)
    3. repete o passo 2 até a batalha acabar (status 'finished')

No PvP será igual: o turno só é resolvido quando os dois jogadores escolheram.
"""
import random

from django.db import transaction

from .battle import STRUGGLE, choose_best_move, run_turn
from .combatant import (IV_PADRAO_SELVAGEM, combatant_from_captured,
                        combatant_from_species)
from .experience import battle_xp, grant_experience
from .models import Battle, BattleAction, BattleParticipant

IV_KEYS = ('iv_hp', 'iv_ataque', 'iv_defesa',
           'iv_ataque_especial', 'iv_defesa_especial', 'iv_velocidade')


class BattleError(Exception):
    """Erro de regra da batalha (ex.: golpe que o pokemon não conhece). A view mostra a mensagem."""


# ---------- criar a batalha ----------

def start_wild_battle(perfil, captured_pokemon, wild_species, wild_level, wild_ivs=None):
    """Cria uma batalha 1v1: pokemon do jogador (lado 1) contra um selvagem (lado 2)."""
    if captured_pokemon.jogador_id != perfil.pk:
        raise BattleError("Esse pokemon não é seu.")
    if Battle.objects.filter(status='active', participants__player=perfil).exists():
        raise BattleError("Você já tem uma batalha em andamento.")

    if wild_ivs is None:
        wild_ivs = {key: IV_PADRAO_SELVAGEM for key in IV_KEYS}
    player_ivs = {key: getattr(captured_pokemon, key) for key in IV_KEYS}

    with transaction.atomic():
        battle = Battle.objects.create(mode='wild')
        _create_participant(battle, side=1, species=captured_pokemon.especie,
                            level=captured_pokemon.nivel, ivs=player_ivs,
                            player=perfil, captured_pokemon=captured_pokemon)
        _create_participant(battle, side=2, species=wild_species,
                            level=wild_level, ivs=wild_ivs)
    return battle


def _create_participant(battle, side, species, level, ivs, player=None, captured_pokemon=None):
    participant = BattleParticipant(battle=battle, side=side, species=species, level=level,
                                    ivs=ivs, player=player, captured_pokemon=captured_pokemon,
                                    current_hp=0)
    participant.current_hp = to_combatant(participant).max_hp   # começa com HP cheio
    participant.save()
    return participant


# ---------- participante <-> Combatant ----------

def to_combatant(participant):
    """Monta a ficha de batalha (Combatant) a partir do que está salvo no banco."""
    if participant.captured_pokemon is not None:
        combatant = combatant_from_captured(participant.captured_pokemon)
        if participant.captured_pokemon.nivel != participant.level:
            # O pokemon subiu de nível no fim desta batalha: a ficha da batalha
            # continua no nível em que ela começou (status e HP máximo daquele nível).
            same_level = combatant_from_species(participant.species, participant.level, participant.ivs)
            same_level.name, same_level.moves = combatant.name, combatant.moves
            combatant = same_level
    else:
        combatant = combatant_from_species(participant.species, participant.level, participant.ivs)
    if participant.pk:   # já existe no banco: usa o HP salvo, não o HP cheio
        combatant.current_hp = participant.current_hp
    return combatant


def _find_battle_move(combatant, move):
    """Acha, entre os golpes que o pokemon conhece, o golpe com aquele id."""
    if move is None:
        return STRUGGLE
    for battle_move in combatant.moves:
        if battle_move.move_id == move.pk:
            return battle_move
    raise BattleError(f"Esse pokemon não conhece o golpe {move.nome}.")


# ---------- jogar um turno ----------

def choose_move(battle, perfil, move, rng=random):
    """
    O jogador escolhe o golpe do turno. A IA escolhe também, e se todos já
    escolheram, o turno é resolvido. Devolve a lista de BattleAction do turno
    (lista vazia se ainda falta alguém escolher, o que só acontece no PvP).
    """
    with transaction.atomic():
        battle = Battle.objects.select_for_update().get(pk=battle.pk)   # evita dois cliques ao mesmo tempo
        if battle.status != 'active':
            raise BattleError("Essa batalha já terminou.")

        participants = list(battle.participants.select_related('species', 'captured_pokemon'))
        mine = next((p for p in participants if p.player_id == perfil.pk), None)
        if mine is None:
            raise BattleError("Você não está nessa batalha.")

        combatant = to_combatant(mine)
        if move is None and combatant.moves:
            raise BattleError("Escolha um golpe.")
        if move is not None:
            _find_battle_move(combatant, move)   # só valida; levanta erro se não conhecer
        mine.chosen_move = move
        mine.save(update_fields=['chosen_move'])

        for participant in participants:
            if participant.is_ai:
                _choose_ai_move(participant, participants, rng)

        if any(p.player_id is not None and p.chosen_move_id is None and _has_moves(p)
               for p in participants):
            return []   # PvP: ainda falta o outro jogador
        return resolve_turn(battle, participants, rng)


def _has_moves(participant):
    return bool(to_combatant(participant).moves)


def _choose_ai_move(participant, participants, rng):
    opponent = next(p for p in participants if p.side != participant.side)
    best = choose_best_move(to_combatant(participant), to_combatant(opponent), rng)
    participant.chosen_move_id = best.move_id
    participant.save(update_fields=['chosen_move'])


def resolve_turn(battle, participants, rng=random):
    """Executa o turno com os golpes escolhidos, salva HP, histórico e o resultado."""
    side1 = next(p for p in participants if p.side == 1)
    side2 = next(p for p in participants if p.side == 2)
    c1, c2 = to_combatant(side1), to_combatant(side2)
    move1 = _find_battle_move(c1, side1.chosen_move)
    move2 = _find_battle_move(c2, side2.chosen_move)

    events = run_turn(c1, move1, c2, move2, rng)

    actions = []
    for order, event in enumerate(events, start=1):
        attacker, target = (side1, side2) if event['attacker_is_player'] else (side2, side1)
        used = side1.chosen_move if attacker is side1 else side2.chosen_move
        actions.append(BattleAction.objects.create(
            battle=battle, turn=battle.turn, order=order,
            attacker=attacker, target=target, move=used, move_name=event['move'],
            hit=event['hit'], damage=event['damage'], critical=event['critical'],
            effectiveness=event['effectiveness'], target_hp_after=event['target_hp'],
        ))

    side1.current_hp, side2.current_hp = c1.current_hp, c2.current_hp
    for participant in (side1, side2):
        participant.chosen_move = None
        participant.save(update_fields=['current_hp', 'chosen_move'])

    if c2.is_fainted:
        battle.status, battle.winner_side = 'finished', 1
    elif c1.is_fainted:
        battle.status, battle.winner_side = 'finished', 2
    else:
        battle.turn += 1
    battle.save()

    if battle.status == 'finished':
        _award_experience(battle, (side1, side2))
    return actions


def _award_experience(battle, participants):
    """No fim da batalha, cada pokemon de jogador ganha XP (quem perde ganha menos)."""
    for participant in participants:
        if participant.captured_pokemon is None:
            continue   # selvagem não ganha XP
        opponent = next(p for p in participants if p.side != participant.side)
        won = participant.side == battle.winner_side
        xp = battle_xp(opponent.species, opponent.level, won=won)
        level_before, level_after = grant_experience(participant.captured_pokemon, xp)
        participant.xp_gained = xp
        participant.level_before = level_before
        participant.level_after = level_after
        participant.save(update_fields=['xp_gained', 'level_before', 'level_after'])


def flee(battle, perfil):
    """Fugir da batalha selvagem (sempre funciona, por enquanto)."""
    if battle.mode != 'wild' or battle.status != 'active':
        raise BattleError("Não dá para fugir dessa batalha.")
    if not battle.participants.filter(player=perfil).exists():
        raise BattleError("Você não está nessa batalha.")
    battle.status = 'fled'
    battle.save(update_fields=['status', 'updated_at'])
