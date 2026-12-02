from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from pokedex.gacha import calcular_raridade_geral
from pokedex.models import EspeciePokemon, Move
from pokedex.team import next_ready, team
from shop.lures import roll_wild_encounter
from shop.models import InventoryItem, Item

from . import auto
from .capture import catch_chance, chance_label
from .damage import SELF_TARGETS
from .models import AutoBattleRun, Battle
from .services import (IV_KEYS, BattleError, choose_move, flee, roll_wild_level, start_wild_battle,
                       throw_ball, to_combatant)
from .variable_power import is_special_damage_move

CATEGORY_LABELS = {'fisico': 'Físico', 'especial': 'Especial', 'status': 'Status'}
# Etiqueta curta de condição, como nos jogos
STATUS_LABELS = {'paralysis': 'PAR', 'burn': 'QUE', 'poison': 'ENV', 'sleep': 'DOR', 'freeze': 'CON'}
STAGE_LABELS = {
    'attack': 'Atq', 'defense': 'Def', 'special-attack': 'Atq Esp', 'special-defense': 'Def Esp',
    'speed': 'Vel', 'accuracy': 'Prec', 'evasion': 'Eva',
}


def _active_battle(perfil):
    return Battle.objects.filter(status='active', participants__player=perfil).first()


@login_required
def battle_home(request):
    """Link 'Batalha' do menu: abre a batalha em andamento ou explica como começar uma."""
    battle = _active_battle(request.user.perfiljogador)
    if battle:
        return redirect('battle_detail', battle_id=battle.pk)
    messages.info(request, "Monte sua equipe e clique em BATALHAR para encontrar um selvagem. "
                           "Na batalha, dá para jogar pokébolas e capturá-lo.")
    return redirect('team')


@login_required
@require_POST
def start_wild_battle_view(request):
    """Começa uma batalha selvagem com a equipe: entra o primeiro da ordem que não desmaiou."""
    perfil = request.user.perfiljogador
    active = _active_battle(perfil)
    if active:
        messages.info(request, "Você já tem uma batalha em andamento.")
        return redirect('battle_detail', battle_id=active.pk)

    lead = next_ready(perfil)
    if lead is None:
        if team(perfil).exists():
            messages.error(request, "Toda a sua equipe está desmaiada. Cure-a no Centro Pokémon.")
            return redirect('pokemon_center')
        messages.error(request, "Sua equipe está vazia. Coloque pelo menos um pokémon nela.")
        return redirect('team')

    # Sorteio do selvagem: a pokelure ativa (se houver) gasta 1 uso e puxa raridades mais altas
    wild_species, wild_ivs, lure = roll_wild_encounter(perfil)
    if wild_species is None:
        messages.error(request, "A Pokédex ainda está vazia: não há selvagens para encontrar.")
        return redirect('team')
    wild_level = roll_wild_level(lead.nivel)
    try:
        battle = start_wild_battle(perfil, lead, wild_species, wild_level, wild_ivs, lure=lure)
    except BattleError as error:
        messages.error(request, str(error))
        return redirect('team')
    return redirect('battle_detail', battle_id=battle.pk)


def _get_my_battle(request, battle_id):
    """Só deixa abrir batalhas em que o usuário logado participa (senão, 404)."""
    battles = Battle.objects.filter(participants__player=request.user.perfiljogador).distinct()
    return get_object_or_404(battles, pk=battle_id)


@login_required
def battle_detail(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    all_participants = list(battle.participants.select_related('species', 'captured_pokemon')
                            .order_by('side', 'position'))
    participants = {p.side: p for p in all_participants if p.active}
    mine, opponent = participants[1], participants[2]
    # Pokémon da equipe que entraram antes e desmaiaram nesta batalha
    benched = [p for p in all_participants if p.side == 1 and not p.active]

    my_combatant = to_combatant(mine)
    opponent_combatant = to_combatant(opponent)

    moves = []
    for battle_move in my_combatant.moves:
        moves.append({
            'id': battle_move.move_id,
            'name': battle_move.name.replace('-', ' '),
            'type': battle_move.type,
            'category': CATEGORY_LABELS.get(battle_move.category, battle_move.category),
            'power': battle_move.power or ('varia' if is_special_damage_move(battle_move) else '—'),
            'accuracy': battle_move.accuracy or '—',
            'pp_left': my_combatant.pp_left(battle_move),
            'pp': battle_move.pp,
        })
    # Sem PP em nenhum golpe (ou sem golpes): só resta o Struggle
    only_struggle = not my_combatant.usable_moves()

    # Mostra o que aconteceu no último turno jogado
    last_turn = battle.turn if battle.status != 'active' else battle.turn - 1
    last_actions = list(battle.actions.filter(turn=last_turn)
                        .select_related('attacker__species', 'attacker__captured_pokemon', 'move',
                                        'target__species'))
    turn_animation = [_animation_step(action) for action in last_actions]
    _add_switch_animation(turn_animation, last_actions, all_participants)

    # Pokébolas do inventário, com a chance de captura de cada uma agora
    balls = []
    if battle.status == 'active' and battle.mode == 'wild':
        owned = (InventoryItem.objects
                 .filter(player=request.user.perfiljogador, item__kind=Item.KIND_POKEBALL, quantity__gt=0)
                 .select_related('item').order_by('item__price'))
        for entry in owned:
            chance = catch_chance(opponent.species.capture_rate, entry.item,
                                  opponent.current_hp, opponent_combatant.max_hp)
            balls.append({'item': entry.item, 'quantity': entry.quantity, 'chance': chance_label(chance)})

    wild_iv_rarity = calcular_raridade_geral({key: opponent.ivs.get(key, 0) for key in IV_KEYS})

    return render(request, 'battles/battle_detail.html', {
        'battle': battle,
        'balls': balls,
        'wild_iv_rarity': wild_iv_rarity,
        'wild_iv_rarity_label': dict(EspeciePokemon.RARIDADE_CHOICES)[wild_iv_rarity],
        'mine': _side_context(mine, my_combatant),
        'opponent': _side_context(opponent, opponent_combatant),
        'moves': moves,
        'only_struggle': only_struggle,
        'log': [_describe(action) for action in last_actions],
        'last_turn': last_turn,
        'turn_animation': turn_animation,
        'team_results': [_side_context(p, to_combatant(p)) for p in benched],
        'bench': _bench(request.user.perfiljogador, all_participants, mine),
        # Evolução no fim da batalha (lista de passos; vazia = não evoluiu)
        'evolution': mine.evolution,
        'evolution_key': f'batalha-{battle.pk}',
        'evolution_name': mine.captured_pokemon.apelido if mine.captured_pokemon else '',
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
        'coins_gained': participant.coins_gained,
        'level_up': (participant.level_after or 0) > (participant.level_before or 0),
        'level_after': participant.level_after,
        'status': participant.status,
        'status_label': STATUS_LABELS.get(participant.status, ''),
        'stages': [
            {'label': STAGE_LABELS[stat], 'value': value}
            for stat, value in (participant.stat_stages or {}).items()
            if value and stat in STAGE_LABELS
        ],
    }


def _bench(perfil, all_participants, mine):
    """Fileira da equipe na tela de batalha: quem está em campo, quem desmaiou, quem espera."""
    in_battle = {p.captured_pokemon_id for p in all_participants if p.side == 1}
    bench = []
    for pokemon in team(perfil):
        if pokemon.pk == mine.captured_pokemon_id:
            state = 'em campo'
        elif pokemon.desmaiado:
            state = 'desmaiado'
        elif pokemon.pk in in_battle:
            state = 'já lutou'
        else:
            state = 'pronto'
        bench.append({'pokemon': pokemon, 'state': state})
    return bench


def _participant_card(participant):
    """Nome, nível, sprite e HP máximo, para a animação trocar o pokemon na hora certa."""
    return {
        'name': _name(participant),
        'level': participant.level,
        'sprite': participant.species.sprite_url or '',
        'alt': participant.species.nome,
        'max_hp': to_combatant(participant).max_hp,
    }


def _add_switch_animation(steps, actions, all_participants):
    """
    Se o pokemon do jogador desmaiou neste turno e o próximo da equipe entrou, a animação
    começa mostrando quem desmaiou (from) e troca para quem entrou (to) no passo 'switch'.
    """
    for step, action in zip(steps, actions):
        if action.kind != 'switch':
            continue
        previous = next((p for p in all_participants
                         if p.side == 1 and p.position == action.attacker.position - 1), None)
        if previous is not None:
            step['from'] = _participant_card(previous)
        step['to'] = _participant_card(action.attacker)


def _animation_step(action):
    """Dados que o battle-fx.js usa para animar a ação e tocar o som do tipo."""
    side_of_attacker = 'mine' if action.attacker.side == 1 else 'opponent'
    move = action.move
    hp_before = action.hp_before or [None, None]
    hp_after = action.hp_after or [None, None]
    if action.kind == 'switch':
        return {
            'kind': 'switch',
            'attacker': 'mine',
            'hp_before': {'mine': hp_before[0], 'opponent': hp_before[1]},
            'hp_after': {'mine': hp_after[0], 'opponent': hp_after[1]},
        }
    if action.kind == 'capture':
        return {
            'kind': 'capture',
            'attacker': side_of_attacker,
            'caught': action.hit,
            'cry_url': (action.target.species.cry_url or '') if action.hit else '',
            'hp_before': {'mine': hp_before[0], 'opponent': hp_before[1]},
            'hp_after': {'mine': hp_after[0], 'opponent': hp_after[1]},
        }
    return {
        'kind': action.kind,
        'attacker': side_of_attacker,
        'type': move.tipo if move else 'normal',   # Struggle não tem Move: conta como normal
        'status_move': bool(move and move.categoria == 'status'),
        'self_target': bool(move and move.alvo in SELF_TARGETS),
        'hit': action.hit,
        'damage': action.damage,
        'critical': action.critical,
        'effectiveness': action.effectiveness,
        # HP dos dois lados antes e depois (lado 1 = meu, lado 2 = oponente)
        'hp_before': {'mine': hp_before[0], 'opponent': hp_before[1]},
        'hp_after': {'mine': hp_after[0], 'opponent': hp_after[1]},
    }


def _describe(action):
    """Transforma um BattleAction numa frase para o jogador ler."""
    if action.kind != 'move':
        # 'cant_move', 'info', 'residual', 'capture' e 'switch' já vêm com a frase pronta
        return ' '.join(_with_prefix(m, action) for m in action.messages)

    attacker = action.attacker
    prefix = '' if attacker.side == 1 else 'O selvagem '
    lines = [f"{prefix}{_name(attacker)} usou {action.move_name.replace('-', ' ')}!"]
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
    lines.extend(action.messages)
    if action.target_hp_after == 0:
        lines.append("O alvo desmaiou!")
    elif action.hp_after and action.hp_after[0 if attacker.side == 1 else 1] == 0:
        lines.append(f"{_name(attacker)} desmaiou!")
    return ' '.join(lines)


def _name(participant):
    captured = participant.captured_pokemon
    return captured.apelido if captured and captured.apelido else participant.species.nome


def _with_prefix(message, action):
    """Nas frases prontas, deixa claro quando é o pokemon selvagem."""
    if action.attacker.side != 1 and message.startswith(_name(action.attacker)):
        return 'O selvagem ' + message
    return message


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
    return redirect('team')


@login_required
@require_POST
def throw_ball_view(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    item_id = request.POST.get('item', '')
    ball = get_object_or_404(Item, pk=item_id if item_id.isdigit() else 0, kind=Item.KIND_POKEBALL)
    try:
        throw_ball(battle, request.user.perfiljogador, ball)
    except BattleError as error:
        messages.error(request, str(error))
    return redirect('battle_detail', battle_id=battle.pk)


# ---------- auto-batalha (fase 6, regras em battles/auto.py) ----------

@login_required
def auto_battle_view(request):
    """Página da auto-batalha: configuração (parada e captura por raridade) e o botão de começar."""
    perfil = request.user.perfiljogador
    if request.method == 'POST':
        auto.save_settings(
            perfil,
            stop_species=request.POST.getlist('stop_species'),
            stop_iv=request.POST.getlist('stop_iv'),
            capture_species={r: request.POST.get(f'capture_species_{r}', '') for r in auto.RARITY_ORDER},
            capture_iv={r: request.POST.get(f'capture_iv_{r}', '') for r in auto.RARITY_ORDER},
            encounters=request.POST.get('encounters'),
        )
        messages.success(request, "Configuração da auto-batalha salva.")
        return redirect('auto_battle')

    settings = auto.get_settings(perfil)
    owned = dict(InventoryItem.objects.filter(player=perfil, item__kind=Item.KIND_POKEBALL)
                 .values_list('item__rarity', 'quantity'))
    balls = [{'item': item, 'quantity': owned.get(item.rarity, 0)}
             for item in Item.objects.filter(kind=Item.KIND_POKEBALL).order_by('price')]
    rows = [{
        'rarity': rarity,
        'label': label,
        'stop_species': rarity in settings.stop_species,
        'stop_iv': rarity in settings.stop_iv,
        'capture_species': settings.capture_species.get(rarity, ''),
        'capture_iv': settings.capture_iv.get(rarity, ''),
    } for rarity, label in EspeciePokemon.RARIDADE_CHOICES]
    return render(request, 'battles/auto_battle.html', {
        'settings': settings,
        'rows': rows,
        'balls': balls,
        'max_encounters': auto.MAX_ENCOUNTERS,
        'equipe': list(team(perfil)),
        'pode_batalhar': next_ready(perfil) is not None,
        'active_battle': _active_battle(perfil),
        'runs': AutoBattleRun.objects.filter(player=perfil)[:5],
    })


@login_required
@require_POST
def auto_battle_start(request):
    """Começa uma rodada: vários encontros seguidos no automático, depois mostra o resumo."""
    perfil = request.user.perfiljogador
    try:
        run = auto.run_auto(perfil, request.POST.get('encounters'))
    except BattleError as error:
        messages.error(request, str(error))
        active = _active_battle(perfil)
        if active:
            return redirect('battle_detail', battle_id=active.pk)
        return redirect('auto_battle')
    return redirect('auto_battle_summary', run_id=run.pk)


@login_required
def auto_battle_summary(request, run_id):
    run = get_object_or_404(AutoBattleRun, pk=run_id, player=request.user.perfiljogador)
    stopped = run.stopped_battle if run.stopped_battle and run.stopped_battle.status == 'active' else None
    return render(request, 'battles/auto_summary.html', {
        'run': run,
        'totals': run.totals,
        'stopped': stopped,
        'stopped_result': run.results[-1] if stopped and run.results else None,
    })


@login_required
@require_POST
def battle_auto_view(request, battle_id):
    """Botão AUTO na tela de batalha: termina esta batalha no automático (com a regra de captura)."""
    battle = _get_my_battle(request, battle_id)
    if battle.status != 'active':
        messages.error(request, "Essa batalha já terminou.")
        return redirect('battle_detail', battle_id=battle.pk)
    try:
        result = auto.auto_fight(battle, request.user.perfiljogador)
    except BattleError as error:
        messages.error(request, str(error))
        return redirect('battle_detail', battle_id=battle.pk)
    text = f"Auto-batalha: {result['outcome_label'].lower()} em {result['turns']} turno(s)."
    if result['balls']:
        text += f" Pokébolas usadas: {len(result['balls'])}."
    for note in result['notes']:
        text += f' {note}'
    messages.info(request, text)
    return redirect('battle_detail', battle_id=battle.pk)
