import random

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from pokedex.models import EspeciePokemon, Move, PokemonCapturado

from .models import Battle
from .services import BattleError, choose_move, flee, start_wild_battle, to_combatant

# O selvagem aparece num nível parecido com o do seu pokemon: de 2 abaixo até 1 acima.
WILD_LEVEL_RANGE = (-2, 1)

CATEGORY_LABELS = {'fisico': 'Físico', 'especial': 'Especial', 'status': 'Status'}


def _active_battle(perfil):
    return Battle.objects.filter(status='active', participants__player=perfil).first()


@login_required
def battle_home(request):
    """Link 'Batalha' do menu: abre a batalha em andamento ou explica como começar uma."""
    battle = _active_battle(request.user.perfiljogador)
    if battle:
        return redirect('battle_detail', battle_id=battle.pk)
    messages.info(request, "Escolha um pokémon do seu time e clique em BATALHAR para encontrar um selvagem.")
    return redirect('my_pokemons')


@login_required
@require_POST
def start_wild_battle_view(request, captura_id):
    perfil = request.user.perfiljogador
    captura = get_object_or_404(PokemonCapturado, pk=captura_id, jogador=perfil)

    active = _active_battle(perfil)
    if active:
        messages.info(request, "Você já tem uma batalha em andamento.")
        return redirect('battle_detail', battle_id=active.pk)

    wild_species = EspeciePokemon.objects.order_by('?').first()
    wild_level = max(1, captura.nivel + random.randint(*WILD_LEVEL_RANGE))
    try:
        battle = start_wild_battle(perfil, captura, wild_species, wild_level)
    except BattleError as error:
        messages.error(request, str(error))
        return redirect('pokemon_detail', captura_id=captura.pk)
    return redirect('battle_detail', battle_id=battle.pk)


def _get_my_battle(request, battle_id):
    """Só deixa abrir batalhas em que o usuário logado participa (senão, 404)."""
    return get_object_or_404(Battle, pk=battle_id,
                             participants__player=request.user.perfiljogador)


@login_required
def battle_detail(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    participants = {p.side: p for p in battle.participants.select_related('species', 'captured_pokemon')}
    mine, opponent = participants[1], participants[2]

    my_combatant = to_combatant(mine)
    opponent_combatant = to_combatant(opponent)

    moves = []
    move_ids = [m.move_id for m in my_combatant.moves if m.move_id]
    db_moves = Move.objects.in_bulk(move_ids)
    for battle_move in my_combatant.moves:
        moves.append({
            'id': battle_move.move_id,
            'name': battle_move.name.replace('-', ' '),
            'type': battle_move.type,
            'category': CATEGORY_LABELS.get(battle_move.category, battle_move.category),
            'power': battle_move.power or '—',
            'accuracy': battle_move.accuracy or '—',
            'pp': db_moves[battle_move.move_id].pp if battle_move.move_id in db_moves else '—',
        })

    # Mostra o que aconteceu no último turno jogado
    last_turn = battle.turn if battle.status != 'active' else battle.turn - 1
    last_actions = list(battle.actions.filter(turn=last_turn)
                        .select_related('attacker__species', 'attacker__captured_pokemon', 'move'))

    return render(request, 'battles/battle_detail.html', {
        'battle': battle,
        'mine': _side_context(mine, my_combatant),
        'opponent': _side_context(opponent, opponent_combatant),
        'moves': moves,
        'log': [_describe(action, mine) for action in last_actions],
        'last_turn': last_turn,
        'turn_animation': [_animation_step(action, mine) for action in last_actions],
    })


def _side_context(participant, combatant):
    percent = round(participant.current_hp / combatant.max_hp * 100) if combatant.max_hp else 0
    if percent > 50:
        hp_color = 'high'
    elif percent > 20:
        hp_color = 'mid'
    else:
        hp_color = 'low'
    return {
        'name': combatant.name,
        'species': participant.species,
        'level': participant.level,
        'types': [t for t in combatant.types if t],
        'current_hp': participant.current_hp,
        'max_hp': combatant.max_hp,
        'hp_percent': percent,
        'hp_color': hp_color,
        'fainted': participant.current_hp <= 0,
        'xp_gained': participant.xp_gained,
        'level_up': (participant.level_after or 0) > (participant.level_before or 0),
        'level_after': participant.level_after,
    }


def _animation_step(action, mine):
    """Dados que o battle-fx.js usa para animar o golpe e tocar o som do tipo."""
    return {
        'attacker': 'mine' if action.attacker_id == mine.pk else 'opponent',
        'type': action.move.tipo if action.move else 'normal',   # Struggle não tem Move: conta como normal
        'hit': action.hit,
        'damage': action.damage,
        'critical': action.critical,
        'effectiveness': action.effectiveness,
        'target_hp_before': action.target_hp_after + action.damage,
        'target_hp_after': action.target_hp_after,
    }


def _describe(action, mine):
    """Transforma um BattleAction numa frase para o jogador ler."""
    attacker = action.attacker
    who = attacker.captured_pokemon.apelido if attacker.captured_pokemon and attacker.captured_pokemon.apelido else attacker.species.nome
    prefix = '' if attacker.pk == mine.pk else 'O selvagem '
    lines = [f"{prefix}{who} usou {action.move_name.replace('-', ' ')}!"]
    if not action.hit:
        lines.append("Mas errou!")
    elif action.effectiveness == 0:
        lines.append("Não teve efeito...")
    elif action.damage:
        if action.critical:
            lines.append("Acerto crítico!")
        if action.effectiveness > 1:
            lines.append("É super efetivo!")
        elif action.effectiveness < 1:
            lines.append("Não é muito efetivo...")
        lines.append(f"Causou {action.damage} de dano.")
    if action.target_hp_after == 0:
        lines.append("O alvo desmaiou!")
    return ' '.join(lines)


@login_required
@require_POST
def choose_move_view(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    move_id = request.POST.get('move', '')
    move = Move.objects.filter(pk=move_id).first() if move_id.isdigit() else None
    try:
        choose_move(battle, request.user.perfiljogador, move)
    except BattleError as error:
        messages.error(request, str(error))
    return redirect('battle_detail', battle_id=battle.pk)


@login_required
@require_POST
def flee_view(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    try:
        flee(battle, request.user.perfiljogador)
        messages.info(request, "Você fugiu da batalha.")
    except BattleError as error:
        messages.error(request, str(error))
        return redirect('battle_detail', battle_id=battle.pk)
    return redirect('my_pokemons')
