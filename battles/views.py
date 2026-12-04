from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.security import parse_int, rate_limit
from pokedex.gacha import calcular_raridade_geral
from pokedex.models import EspeciePokemon, Move
from pokedex.team import next_ready, team
from shop.lures import roll_wild_encounter
from shop.models import InventoryItem, Item

from . import auto, pvp
from .capture import catch_chance, chance_label
from .damage import SELF_TARGETS
from .field import ROOM_LABELS, SIDE_LABELS, TERRAIN_LABELS, WEATHER_LABELS
from .models import AutoBattleRun, Battle
from .services import (IV_KEYS, BattleError, battle_field, choose_move, flee, roll_wild_level,
                       start_wild_battle, throw_ball, to_combatant)
from .variable_power import is_special_damage_move
from .volatile import VOLATILE_LABELS, can_escape, forced_move, forced_reason, move_restriction

CATEGORY_LABELS = {'fisico': 'Físico', 'especial': 'Especial', 'status': 'Status'}
# Etiqueta curta de condição, como nos jogos
STATUS_LABELS = {'paralysis': 'PAR', 'burn': 'QUE', 'poison': 'ENV', 'toxic': 'TOX', 'sleep': 'DOR',
                 'freeze': 'CON'}
STAGE_LABELS = {
    'attack': 'Atq', 'defense': 'Def', 'special-attack': 'Atq Esp', 'special-defense': 'Def Esp',
    'speed': 'Vel', 'accuracy': 'Prec', 'evasion': 'Eva',
}


def _active_battle(perfil):
    return Battle.objects.filter(status='active', participants__player=perfil).first()


@login_required
def battle_home(request):
    """
    Atalho /batalha/: abre a batalha em andamento ou cai na página "Equipe e batalha" (/equipe/).
    Equipe e Batalha eram duas entradas no menu para quase a mesma tela; agora a página da
    equipe é o ponto de partida das batalhas (painel com selvagem, auto-batalha e PvP), então
    aqui não precisa mais de aviso. A URL continua existindo para links antigos (home, captura).
    """
    battle = _active_battle(request.user.perfiljogador)
    if battle:
        return redirect('battle_detail', battle_id=battle.pk)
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
    perfil = request.user.perfiljogador
    is_pvp = battle.mode == 'pvp'
    # Lado de quem está vendo: na selvagem é sempre 1; no PvP o desafiado é o lado 2.
    # ⚠ Tudo na tela é do ponto de vista de quem vê ("mine" = meu lado), inclusive a animação.
    my_side = pvp.side_of(battle, perfil) or 1
    foe_side = 2 if my_side == 1 else 1
    all_participants = list(battle.participants.select_related('species', 'captured_pokemon', 'player')
                            .order_by('side', 'position'))
    participants = {p.side: p for p in all_participants if p.active}
    mine, opponent = participants[my_side], participants[foe_side]
    # Pokémon da equipe que entraram antes e desmaiaram nesta batalha (XP no fim)
    benched = [p for p in all_participants if p.side == my_side and not p.active and p.entered]

    my_combatant = to_combatant(mine)
    opponent_combatant = to_combatant(opponent)
    field = battle_field(battle)
    field.pvp = is_pvp

    # Golpe obrigatório (recarga, 2º turno do Fly/Solar Beam, Outrage...): só aparece CONTINUAR
    forced = forced_move(my_combatant) if battle.status == 'active' else None
    escape_ok, escape_reason = can_escape(my_combatant, field)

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
            # Disable, Taunt, Encore, Torment... ('' = pode usar)
            'blocked': move_restriction(my_combatant, battle_move, opponent_combatant, field),
        })
    # Sem PP em nenhum golpe utilizável (ou sem golpes): só resta o Struggle
    only_struggle = not forced and not my_combatant.usable_moves(opponent_combatant, field)

    # Mostra o que aconteceu no último turno jogado
    last_turn = battle.turn if battle.status != 'active' else battle.turn - 1
    last_actions = list(battle.actions.filter(turn=last_turn)
                        .select_related('attacker__species', 'attacker__captured_pokemon', 'move',
                                        'target__species', 'attacker__player__usuario',
                                        'switched_out__species', 'switched_out__captured_pokemon'))
    turn_animation = [_animation_step(action, my_side) for action in last_actions]
    _add_switch_animation(turn_animation, last_actions, all_participants, my_side)
    opponent_user = opponent.player.usuario.username if opponent.player_id else ''

    # Pokébolas do inventário, com a chance de captura de cada uma agora
    balls = []
    if battle.status == 'active' and battle.mode == 'wild':
        owned = (InventoryItem.objects
                 .filter(player=perfil, item__kind=Item.KIND_POKEBALL, quantity__gt=0)
                 .select_related('item').order_by('item__price'))
        for entry in owned:
            chance = catch_chance(opponent.species.capture_rate, entry.item,
                                  opponent.current_hp, opponent_combatant.max_hp)
            balls.append({'item': entry.item, 'quantity': entry.quantity, 'chance': chance_label(chance)})

    wild_iv_rarity = calcular_raridade_geral({key: opponent.ivs.get(key, 0) for key in IV_KEYS})

    context = {
        'battle': battle,
        'is_pvp': is_pvp,
        'balls': balls,
        'wild_iv_rarity': wild_iv_rarity,
        'wild_iv_rarity_label': dict(EspeciePokemon.RARIDADE_CHOICES)[wild_iv_rarity],
        'mine': _side_context(mine, my_combatant, field),
        'opponent': _side_context(opponent, opponent_combatant, field),
        'moves': moves,
        'only_struggle': only_struggle,
        'forced': {'name': forced.name.replace('-', ' '), 'reason': forced_reason(my_combatant)}
        if forced else None,
        'escape_blocked': '' if escape_ok else escape_reason,
        'field_notes': _field_notes(field, my_side, is_pvp),
        'log': [_describe(action, my_side, is_pvp) for action in last_actions],
        'last_turn': last_turn,
        'turn_animation': turn_animation,
        'team_results': [_side_context(p, to_combatant(p)) for p in benched],
        'bench': [] if is_pvp else _bench(perfil, all_participants, mine),
        # Evolução no fim da batalha (lista de passos; vazia = não evoluiu)
        'evolution': mine.evolution,
        'evolution_key': f'batalha-{battle.pk}',
        'evolution_name': mine.captured_pokemon.apelido if mine.captured_pokemon else '',
        # Cutscene de 10 s do botão AUTO: só uma vez, logo depois do POST (ver battle_auto_view)
        'auto_cutscene': _pop_auto_cutscene(request, 'battle', battle.pk),
    }
    if is_pvp:
        context.update(_pvp_context(battle, perfil, my_side, all_participants, mine, my_combatant,
                                    field, opponent_user))
    return render(request, 'battles/battle_detail.html', context)


def _pvp_context(battle, perfil, my_side, all_participants, mine, my_combatant, field, opponent_user):
    """Parte da tela que só existe no PvP: reservas, quem falta jogar, prazo, resultado."""
    waiting = pvp.waiting_on(battle)
    must_replace = battle.status == 'active' and my_side in battle.pending_switch
    escape_ok, _reason = can_escape(my_combatant, field)
    can_switch = (battle.status == 'active' and not battle.pending_switch and not mine.has_chosen
                  and forced_move(my_combatant) is None and escape_ok)
    reserves = []
    for p in all_participants:
        if p.side != my_side:
            continue
        combatant = to_combatant(p)
        if p.active:
            state = 'desmaiado' if p.current_hp <= 0 else 'em campo'
        elif p.current_hp <= 0:
            state = 'desmaiado'
        else:
            state = 'pronto'
        reserves.append({'participant': p, 'name': _name(p), 'state': state,
                         'hp': p.current_hp, 'max_hp': combatant.max_hp,
                         'status_label': STATUS_LABELS.get(p.status, ''),
                         'can_enter': state == 'pronto' and (must_replace or can_switch)})
    foe_count = sum(1 for p in all_participants if p.side != my_side)
    foe_left = sum(1 for p in all_participants if p.side != my_side and p.current_hp > 0)
    seconds = 0
    if battle.turn_deadline and battle.status == 'active':
        seconds = max(0, int((battle.turn_deadline - timezone.now()).total_seconds()))
    i_acted = my_side not in waiting
    return {
        'opponent_user': opponent_user,
        'reserves': reserves,
        'must_replace': must_replace,
        'can_switch': can_switch,
        'waiting_opponent': battle.status == 'active' and i_acted and bool(waiting),
        'i_acted': i_acted,
        # pode escolher golpe/troca agora (ninguém escolhendo substituto e eu ainda não joguei)
        'can_act': battle.status == 'active' and not battle.pending_switch and not i_acted,
        'foe_balls': [i < foe_left for i in range(foe_count)],   # pokébolas do oponente (cheia = de pé)
        'deadline_seconds': seconds,
        'can_claim_timeout': battle.status == 'active' and i_acted and bool(waiting) and seconds == 0,
        'won': battle.winner_side == my_side,
        'draw': battle.status == 'finished' and battle.winner_side is None,
        'pvp_version': pvp_version(battle),
        'my_side': my_side,
    }


def pvp_version(battle):
    """Muda sempre que algo acontece na batalha: o pvp.js recarrega a tela quando muda."""
    chosen = battle.participants.filter(active=True, has_chosen=True).count()
    return f"{battle.status}-{battle.turn}-{''.join(map(str, battle.pending_switch))}-{chosen}"


def _field_notes(field, my_side=1, is_pvp=False):
    """Linha curta com clima, terreno, salas e telas/armadilhas de cada lado."""
    notes = []
    if field.weather:
        notes.append(f"{WEATHER_LABELS.get(field.weather, field.weather)} ({field.weather_turns})")
    if field.terrain:
        notes.append(f"{TERRAIN_LABELS.get(field.terrain, field.terrain)} ({field.terrain_turns})")
    for room, turns in field.rooms.items():
        if turns and room in ROOM_LABELS:
            notes.append(f"{ROOM_LABELS[room]} ({turns})")
    foe_label = 'lado do oponente' if is_pvp else 'lado selvagem'
    for key, owner in ((str(my_side), 'seu lado'), ('2' if my_side == 1 else '1', foe_label)):
        for name, value in field.sides[key].items():
            if value and name in SIDE_LABELS:
                notes.append(f"{SIDE_LABELS[name]} no {owner}")
    return notes


def _volatile_chips(combatant):
    """Etiquetas dos efeitos temporários (confuso, semente, preso...) para o cartão."""
    chips = []
    for key, label in VOLATILE_LABELS.items():
        value = combatant.volatile.get(key)
        if value:
            # Perish Song e Stockpile mostram o número (contagem / camadas)
            if key == 'perish' and isinstance(value, int):
                label = f'{label} {value}'
            elif key == 'stockpile':
                label = f'{label} {value}'
            chips.append(label)
    return chips


def _side_context(participant, combatant, field=None):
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
        'volatile': _volatile_chips(combatant) if field is not None else [],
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


def _participant_card(participant, my_side=1):
    """Nome, nível, sprite e HP máximo, para a animação trocar o pokemon na hora certa."""
    species = participant.species
    return {
        'name': _name(participant),
        'level': participant.level,
        # ⚠ Do lado de quem vê, a imagem é a de costas (como no battle_detail.html); o CSS só
        #   deixa de espelhar quando o src é um GIF de costas.
        'sprite': species.sprite_costas if participant.side == my_side else species.sprite,
        'alt': participant.species.nome,
        'max_hp': to_combatant(participant).max_hp,
    }


def _add_switch_animation(steps, actions, all_participants, my_side=1):
    """
    Se um pokemon saiu e outro entrou neste turno (desmaio, troca, Roar, U-turn...), a animação
    começa mostrando quem saiu (from) e troca para quem entrou (to) no passo 'switch'.
    """
    for step, action in zip(steps, actions):
        if action.kind != 'switch':
            continue
        previous = action.switched_out
        if previous is None:   # batalha selvagem: quem saiu é o da posição anterior
            previous = next((p for p in all_participants
                             if p.side == action.attacker.side
                             and p.position == action.attacker.position - 1), None)
        if previous is not None:
            step['from'] = _participant_card(previous, my_side)
        step['to'] = _participant_card(action.attacker, my_side)


def _perspective(values, my_side):
    """[HP lado 1, HP lado 2] -> {'mine': ..., 'opponent': ...} do ponto de vista de quem vê."""
    values = values or [None, None]
    if my_side == 2:
        return {'mine': values[1], 'opponent': values[0]}
    return {'mine': values[0], 'opponent': values[1]}


def _animation_step(action, my_side=1):
    """Dados que o battle-fx.js usa para animar a ação e tocar o som do tipo."""
    side_of_attacker = 'mine' if action.attacker.side == my_side else 'opponent'
    move = action.move
    hp_before = _perspective(action.hp_before, my_side)
    hp_after = _perspective(action.hp_after, my_side)
    if action.kind == 'switch':
        return {
            'kind': 'switch',
            'attacker': side_of_attacker,
            'hp_before': hp_before,
            'hp_after': hp_after,
        }
    if action.kind == 'capture':
        return {
            'kind': 'capture',
            'attacker': side_of_attacker,
            'caught': action.hit,
            'cry_url': (action.target.species.cry_url or '') if action.hit else '',
            'hp_before': hp_before,
            'hp_after': hp_after,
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
        # HP dos dois lados antes e depois (do ponto de vista de quem vê)
        'hp_before': hp_before,
        'hp_after': hp_after,
    }


def _describe(action, my_side=1, is_pvp=False):
    """Transforma um BattleAction numa frase para o jogador ler."""
    if action.kind != 'move':
        # 'cant_move', 'info', 'residual', 'capture' e 'switch' já vêm com a frase pronta
        return ' '.join(_with_prefix(m, action, my_side, is_pvp) for m in action.messages)

    attacker = action.attacker
    prefix = '' if attacker.side == my_side else _foe_prefix(attacker, is_pvp)
    lines = [f"{prefix}{_name(attacker)} usou {action.move_name.replace('-', ' ')}!"]
    if not action.hit and not action.messages:
        lines.append("Mas errou!")   # quando falha por outro motivo (Protect, carregando...) a frase vem nas mensagens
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


def _foe_prefix(participant, is_pvp):
    """'O selvagem ' na batalha selvagem; no PvP, 'O <pokemon> de <jogador>' vira '<jogador>: '."""
    if is_pvp and participant.player_id:
        return f"[{participant.player.usuario.username}] "
    return 'O selvagem '


def _with_prefix(message, action, my_side=1, is_pvp=False):
    """Nas frases prontas, deixa claro quando é o pokemon do outro lado."""
    if action.attacker.side != my_side and message.startswith(_name(action.attacker)):
        return _foe_prefix(action.attacker, is_pvp) + message
    return message


@login_required
@require_POST
def choose_move_view(request, battle_id):
    battle = _get_my_battle(request, battle_id)
    move_id = parse_int(request.POST.get('move'))
    move = Move.objects.filter(pk=move_id).first() if move_id is not None else None
    try:
        if battle.mode == 'pvp':
            # PvP: golpe OU troca (switch = id do participante reserva; o pvp.py confere tudo)
            switch_to = request.POST.get('switch') or None
            pvp.submit_action(battle, request.user.perfiljogador, None if switch_to else move,
                              switch_to=switch_to)
        else:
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
    ball = get_object_or_404(Item, pk=parse_int(request.POST.get('item'), default=0),
                             kind=Item.KIND_POKEBALL)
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


# ⚠ Cada clique roda até 20 batalhas inteiras no servidor: limite para ninguém travar o site
#   clicando sem parar (6 rodadas por minuto por jogador).
@login_required
@require_POST
@rate_limit('auto-battle', 6, 60)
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
    # A página de resumo mostra a cutscene (10 s por encontro) só desta vez.
    _queue_auto_cutscene(request, 'run', run.pk, run.results)
    return redirect('auto_battle_summary', run_id=run.pk)


# ---------- cutscene da auto-batalha (static/js/auto-cutscene.js) ----------
# ⚠ A cutscene é só visual: o resultado já foi decidido e salvo no servidor ANTES dela.
#   O navegador recebe só outcome/rótulo de cada encontro (nada que mude o jogo).
# A marca fica na sessão e sai no primeiro GET da página certa: recarregar ou voltar
# pelo histórico NÃO toca a cutscene de novo.
AUTO_CUTSCENE_KEY = 'auto_cutscene'


def _queue_auto_cutscene(request, kind, pk, results):
    scenes = [{'outcome': result['outcome'], 'label': result['outcome_label']}
              for result in results if result.get('outcome') != 'stopped']   # 'stopped' não lutou
    if scenes:
        request.session[AUTO_CUTSCENE_KEY] = {'kind': kind, 'pk': pk, 'scenes': scenes}


def _pop_auto_cutscene(request, kind, pk):
    queued = request.session.get(AUTO_CUTSCENE_KEY)
    if not queued or queued.get('kind') != kind or queued.get('pk') != pk:
        return []
    del request.session[AUTO_CUTSCENE_KEY]
    return queued['scenes']


@login_required
def auto_battle_summary(request, run_id):
    run = get_object_or_404(AutoBattleRun, pk=run_id, player=request.user.perfiljogador)
    stopped = run.stopped_battle if run.stopped_battle and run.stopped_battle.status == 'active' else None
    return render(request, 'battles/auto_summary.html', {
        'run': run,
        'totals': run.totals,
        'stopped': stopped,
        'stopped_result': run.results[-1] if stopped and run.results else None,
        'auto_cutscene': _pop_auto_cutscene(request, 'run', run.pk),
    })


@login_required
@require_POST
@rate_limit('auto-battle-one', 20, 60)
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
    _queue_auto_cutscene(request, 'battle', battle.pk, [result])
    return redirect('battle_detail', battle_id=battle.pk)
