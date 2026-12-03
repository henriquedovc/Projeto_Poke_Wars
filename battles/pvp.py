"""
PvP 1v1: batalha entre dois jogadores, por turnos via HTTP (sem WebSocket).

Decisões do usuário (2026-12-03, PROJECT_CONTEXT seção 10 "PvP"):
- Oponente: desafio pelo nome de usuário; o desafiado aceita ou recusa (PvpChallenge).
- Desmaio NÃO conta: no fim do duelo todos voltam como estavam (não chama team.faint),
  mas só entra na batalha quem não está desmaiado no Centro Pokémon.
- Aposta opcional de moedas (0 = amistoso): os dois pagam no aceite, o vencedor leva 2x,
  empate devolve. XP normal para os dois (quem perde ganha o XP menor, como na selvagem).
- Troca voluntária: TROCAR no lugar do golpe; quando um desmaia o dono escolhe quem entra;
  Roar/Whirlwind/Dragon Tail/Circle Throw forçam troca aleatória; U-turn/Volt Switch/Flip Turn/
  Parting Shot/Teleport/Chilly Reception/Baton Pass/Shed Tail trocam pelo próximo pronto da ordem.
- Nível real de cada pokemon.
- Turno com prazo (TURN_SECONDS). Acabou o prazo: quem já escolheu pode pedir vitória por W.O.
  Botão DESISTIR. Uma batalha ativa por jogador (selvagem ou PvP).

⚠ SEGURANÇA: tudo é conferido aqui no servidor. O cliente só manda "qual golpe" / "quem entra";
o servidor confere que o jogador está na batalha, que o pokemon é dele e está no banco de
reserva daquela batalha, que o golpe é dele, tem PP e não está bloqueado. O turno só é
resolvido quando os dois lados escolheram, dentro de select_for_update (dois cliques ao mesmo
tempo não resolvem o turno duas vezes). A tela do oponente nunca recebe seus golpes.

Fluxo:
    create_challenge -> accept_challenge (cobra aposta, cria Battle 'pvp' com a equipe inteira)
    submit_action (golpe ou troca) x2 -> _resolve_turn
    se alguém desmaiou e tem reserva: battle.pending_switch = [lado] -> choose_replacement
    fim: _finish (status 'finished', winner_side ou empate, moedas, XP, evolução)
"""
import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.security import parse_int
from jogadores.models import PerfilJogador
from shop.economy import ShopError, add_coins, spend_coins

from .battle import run_turn
from .models import Battle, BattleAction, BattleParticipant, PvpChallenge
from .services import (IV_KEYS, BattleError, _award_experience, _create_participant,
                       _display_name, _find_battle_move, _save_state, battle_field, to_combatant)
from .volatile import can_escape, entry_hazards, forced_move, forced_reason, move_restriction

# ⚠ Valores do PvP: se mudar, atualize o PROJECT_CONTEXT_POKE_WARS.md (changelog "PvP").
TURN_SECONDS = 90          # prazo de cada turno (e de escolher quem entra depois de um desmaio)
CHALLENGE_MINUTES = 10     # desafio sem resposta expira
MAX_WAGER = 5000           # aposta máxima por jogador
MIN_TURNS_FOR_XP = 3       # desistir/W.O. antes do 3º turno não dá XP (evita "farm" com conta reserva)

# Efeitos que o Baton Pass passa para quem entra (os estágios de atributo também passam)
BATON_PASS_KEYS = ('confusion', 'focus_energy', 'leech_seed', 'substitute', 'curse', 'ingrain',
                   'aqua_ring', 'perish', 'magnet_rise', 'no_escape')
# Efeitos no OPONENTE que dependem de quem os causou: somem quando este sai de campo
TRAP_KEYS = ('bound', 'no_escape', 'octolock')


class PvpError(BattleError):
    """Erro de regra do PvP. A view mostra a mensagem."""


# ---------- desafios ----------

def expire_old_challenges():
    """Desafios pendentes há mais de CHALLENGE_MINUTES viram 'expired'."""
    limit = timezone.now() - timedelta(minutes=CHALLENGE_MINUTES)
    PvpChallenge.objects.filter(status='pending', created_at__lt=limit).update(status='expired')


def active_battle(perfil):
    """Batalha em andamento do jogador (selvagem ou PvP), ou None."""
    return Battle.objects.filter(status='active', participants__player=perfil).distinct().first()


def ready_team(perfil):
    """Pokémon da equipe que podem lutar (não desmaiados), na ordem de entrada."""
    from pokedex.team import team
    now = timezone.now()
    return [p for p in team(perfil) if p.desmaiado_ate is None or p.desmaiado_ate <= now]


def _parse_wager(value):
    try:
        wager = int(str(value or '0').strip())
    except ValueError as error:
        raise PvpError('A aposta precisa ser um número inteiro.') from error
    if not 0 <= wager <= MAX_WAGER:
        raise PvpError(f'A aposta vai de 0 a {MAX_WAGER} moedas.')
    return wager


def create_challenge(challenger, opponent_username, wager=0):
    """Desafia outro jogador pelo nome de usuário. Ninguém paga nada até o aceite."""
    expire_old_challenges()
    wager = _parse_wager(wager)
    username = (opponent_username or '').strip()
    user = get_user_model().objects.filter(username__iexact=username).first() if username else None
    opponent = PerfilJogador.objects.filter(usuario=user).first() if user else None
    if opponent is None:
        raise PvpError('Jogador não encontrado.')
    if opponent.pk == challenger.pk:
        raise PvpError('Você não pode desafiar a si mesmo.')
    if not opponent.inicial_escolhido:
        raise PvpError('Esse jogador ainda não escolheu o inicial.')
    if not ready_team(challenger):
        raise PvpError('Sua equipe não tem ninguém pronto para lutar.')
    if challenger.moedas < wager:
        raise PvpError('Você não tem moedas suficientes para essa aposta.')
    if active_battle(challenger):
        raise PvpError('Termine sua batalha em andamento antes de desafiar alguém.')
    pair = (Q(challenger=challenger, opponent=opponent) | Q(challenger=opponent, opponent=challenger))
    if PvpChallenge.objects.filter(pair, status='pending').exists():
        raise PvpError('Já existe um desafio pendente entre vocês dois.')
    return PvpChallenge.objects.create(challenger=challenger, opponent=opponent, wager=wager)


def _pending_challenge(challenge_id, **owner):
    expire_old_challenges()
    challenge = (PvpChallenge.objects.select_for_update()
                 .filter(pk=challenge_id, status='pending', **owner).first())
    if challenge is None:
        raise PvpError('Esse desafio não está mais disponível.')
    return challenge


def cancel_challenge(challenge_id, perfil):
    with transaction.atomic():
        challenge = _pending_challenge(challenge_id, challenger=perfil)
        challenge.status = 'cancelled'
        challenge.save(update_fields=['status'])


def decline_challenge(challenge_id, perfil):
    with transaction.atomic():
        challenge = _pending_challenge(challenge_id, opponent=perfil)
        challenge.status = 'declined'
        challenge.save(update_fields=['status'])


def accept_challenge(challenge_id, perfil):
    """O desafiado aceita: cobra a aposta dos dois e começa a batalha. Devolve a Battle."""
    with transaction.atomic():
        challenge = _pending_challenge(challenge_id, opponent=perfil)
        # Trava os dois perfis (ordem fixa por id, para dois aceites ao mesmo tempo não travarem)
        players = list(PerfilJogador.objects.select_for_update()
                       .filter(pk__in=[challenge.challenger_id, challenge.opponent_id]).order_by('pk'))
        challenger = next(p for p in players if p.pk == challenge.challenger_id)
        opponent = next(p for p in players if p.pk == challenge.opponent_id)
        for player, who in ((challenger, 'O desafiante'), (opponent, 'Você')):
            if active_battle(player):
                raise PvpError(f'{who} já está em outra batalha.')
            if not ready_team(player):
                raise PvpError(f'{who} não tem ninguém da equipe pronto para lutar.')
        try:
            spend_coins(challenger, challenge.wager)
        except ShopError as error:
            raise PvpError('O desafiante não tem mais moedas para a aposta.') from error
        try:
            spend_coins(opponent, challenge.wager)
        except ShopError as error:
            raise PvpError('Você não tem moedas suficientes para a aposta.') from error
        battle = start_pvp_battle(challenger, opponent, challenge.wager)
        challenge.status, challenge.battle = 'accepted', battle
        challenge.save(update_fields=['status', 'battle'])
    return battle


def start_pvp_battle(player1, player2, wager=0):
    """
    Cria a Battle 'pvp'. A equipe pronta de cada jogador entra no banco inteira (position = ordem
    da equipe): o primeiro começa em campo, os outros ficam active=False, entered=False.
    Assim a equipe da batalha fica "congelada" (mudar a equipe no meio não muda nada aqui).
    """
    battle = Battle.objects.create(mode='pvp', wager=wager,
                                   turn_deadline=timezone.now() + timedelta(seconds=TURN_SECONDS))
    for side, player in ((1, player1), (2, player2)):
        for position, pokemon in enumerate(ready_team(player), start=1):
            participant = _create_participant(
                battle, side=side, species=pokemon.especie, level=pokemon.nivel,
                ivs={key: getattr(pokemon, key) for key in IV_KEYS},
                player=player, captured_pokemon=pokemon, position=position)
            if position > 1:
                participant.active = participant.entered = False
                participant.save(update_fields=['active', 'entered'])
    return battle


# ---------- consultas ----------

def side_of(battle, perfil):
    """Lado (1 ou 2) do jogador nesta batalha, ou None se ele não está nela."""
    return (battle.participants.filter(player=perfil).values_list('side', flat=True).first())


def roster(battle, side):
    """Todos os pokemon de um lado, na ordem da equipe."""
    return list(battle.participants.filter(side=side)
                .select_related('species', 'captured_pokemon', 'player').order_by('position'))


def bench_ready(battle, side):
    """Reservas que ainda podem entrar (fora de campo, com HP)."""
    return [p for p in roster(battle, side) if not p.active and p.current_hp > 0]


def opponent_player(battle, perfil):
    return (PerfilJogador.objects.filter(battle_participations__battle=battle)
            .exclude(pk=perfil.pk).select_related('usuario').first())


def _actives(battle):
    actives = {p.side: p for p in battle.participants.filter(active=True)
               .select_related('species', 'captured_pokemon', 'player')}
    if len(actives) != 2:
        raise PvpError('Batalha em estado inválido.')
    return actives


def _lock(battle):
    """Relê a batalha travando a linha (dois pedidos ao mesmo tempo esperam um pelo outro)."""
    battle = Battle.objects.select_for_update().get(pk=battle.pk)
    if battle.mode != 'pvp':
        raise PvpError('Essa não é uma batalha entre jogadores.')
    if battle.status != 'active':
        raise PvpError('Essa batalha já terminou.')
    return battle


def _add_context(battle, combatant, participant):
    """Mesmas informações de services._add_context, mas a equipe é a da batalha."""
    side = roster(battle, participant.side)
    combatant.can_switch = any(not p.active and p.current_hp > 0 and p.pk != participant.pk
                               for p in side)
    combatant.party_attacks = [p.species.ataque_base for p in side
                               if p.current_hp > 0 or p.pk == participant.pk]
    combatant.fainted_allies = sum(1 for p in side if p.current_hp == 0 and p.pk != participant.pk)
    return combatant


def _field(battle):
    field = battle_field(battle)
    field.pvp = True
    return field


# ---------- escolher a ação do turno ----------

def submit_action(battle, perfil, move=None, switch_to=None, rng=random):
    """
    O jogador escolhe a ação do turno: um golpe (move, None = golpe obrigatório/Struggle) ou
    uma troca (switch_to = id de um BattleParticipant reserva dele). Quando os dois escolheram,
    o turno é resolvido. Devolve True se o turno foi resolvido agora.
    """
    with transaction.atomic():
        battle = _lock(battle)
        if battle.pending_switch:
            raise PvpError('Esperando a escolha de quem entra no lugar do pokemon desmaiado.')
        actives = _actives(battle)
        mine = next((p for p in actives.values() if p.player_id == perfil.pk), None)
        if mine is None:
            raise PvpError('Você não está nessa batalha.')
        if mine.has_chosen:
            raise PvpError('Você já escolheu. Esperando o oponente.')
        foe = actives[2 if mine.side == 1 else 1]
        combatant, foe_combatant = to_combatant(mine), to_combatant(foe)
        field = _field(battle)

        mine.chosen_move, mine.chosen_switch = None, None
        if switch_to is not None:
            target = _valid_reserve(battle, mine, switch_to)
            if forced_move(combatant) is not None:
                raise PvpError(f"{combatant.name} {forced_reason(combatant)}: não dá para trocar agora.")
            able, reason = can_escape(combatant, field)
            if not able:   # preso (Mean Look, Wrap, Ingrain...): fantasma sempre pode sair
                raise PvpError(reason.replace('fugir', 'sair de campo'))
            mine.chosen_switch = target
        elif forced_move(combatant) is None:
            if move is None and combatant.usable_moves(foe_combatant, field):
                raise PvpError('Escolha um golpe.')
            if move is not None:
                battle_move = _find_battle_move(combatant, move)   # erro se não conhecer o golpe
                if combatant.pp_left(battle_move) == 0:
                    raise PvpError(f"{move.nome.replace('-', ' ')} está sem PP.")
                reason = move_restriction(combatant, battle_move, foe_combatant, field)
                if reason:
                    raise PvpError(reason)
                mine.chosen_move = move
        mine.has_chosen = True
        mine.save(update_fields=['chosen_move', 'chosen_switch', 'has_chosen'])

        foe.refresh_from_db(fields=['has_chosen'])
        if not foe.has_chosen:
            return False
        _resolve_turn(battle, rng)
        return True


def _valid_reserve(battle, mine, participant_id):
    """Confere que o pokemon escolhido para entrar é reserva DESTE jogador NESTA batalha."""
    participant_id = parse_int(participant_id)   # número gigante/inválido -> None (sem erro 500)
    if participant_id is None:
        raise PvpError('Escolha um pokemon da sua equipe.')
    target = (battle.participants.select_related('species', 'captured_pokemon')
              .filter(pk=participant_id, side=mine.side, player_id=mine.player_id).first())
    if target is None:
        raise PvpError('Esse pokemon não está na sua equipe desta batalha.')
    if target.active:
        raise PvpError('Esse pokemon já está em campo.')
    if target.current_hp <= 0:
        raise PvpError('Esse pokemon desmaiou e não pode entrar.')
    return target


# ---------- trocar de pokemon ----------

class _Turn:
    """Estado de um turno sendo resolvido: liga cada Combatant ao seu BattleParticipant."""

    def __init__(self, battle, field, rng):
        self.battle, self.field, self.rng = battle, field, rng
        self.parts = {}      # id(combatant) -> participant
        self.combatants = {}  # participant.pk -> combatant (o mais recente)
        self.actions = []
        self.order = 1

    def register(self, participant, combatant):
        self.parts[id(combatant)] = participant
        self.combatants[participant.pk] = combatant

    def record(self, **fields):
        action = BattleAction.objects.create(battle=self.battle, turn=self.battle.turn,
                                             order=self.order, **fields)
        self.order += 1
        self.actions.append(action)
        return action


def _switch(turn, leaving, leaving_combatant, entering, kind, foe_combatant=None):
    """
    Tira `leaving` de campo e coloca `entering`. Devolve (combatente novo, frases).
    kind: 'switch' (escolha do jogador), 'faint' (entrou no lugar de quem desmaiou), 'drag' (Roar),
    'pivot' (U-turn...), 'baton' (Baton Pass) ou 'shed_tail'.
    Quem sai guarda HP, condição (veneno, sono...) e PP; perde estágios e efeitos temporários.
    """
    field = turn.field
    carried_stages, carried_volatile = {}, {}
    if kind == 'baton':
        carried_stages = dict(leaving_combatant.stages)
        carried_volatile = {k: leaving_combatant.volatile[k] for k in BATON_PASS_KEYS
                            if leaving_combatant.volatile.get(k)}
    elif kind == 'shed_tail' and leaving_combatant.volatile.get('substitute'):
        carried_volatile = {'substitute': leaving_combatant.volatile['substitute']}

    _save_state(leaving, leaving_combatant)
    leaving.stat_stages, leaving.volatile = {}, {}
    leaving_combatant.stages, leaving_combatant.volatile = {}, {}
    leaving.active = False
    leaving.save(update_fields=['current_hp', 'stat_stages', 'status', 'sleep_turns', 'pp_used',
                                'volatile', 'active'])
    if foe_combatant is not None:
        for key in TRAP_KEYS:   # Wrap/Mean Look de quem saiu deixam de prender o oponente
            foe_combatant.volatile.pop(key, None)

    entering.active, entering.entered = True, True
    entering.save(update_fields=['active', 'entered'])
    combatant = to_combatant(entering)
    combatant.side = entering.side
    combatant.stages.update(carried_stages)
    combatant.volatile.update(carried_volatile)
    _add_context(turn.battle, combatant, entering)
    turn.register(entering, combatant)

    owner = entering.player.usuario.username if entering.player_id else ''
    old_name, new_name = _display_name(leaving), _display_name(entering)
    notes = {
        'switch': f"{owner} recolheu {old_name}! Vai, {new_name}!",
        'faint': f"{owner} mandou {new_name}!",
        'drag': f"{new_name} foi arrastado para a batalha!",
        'pivot': f"{old_name} voltou para {owner}! Vai, {new_name}!",
        'baton': f"{new_name} recebeu o bastão de {old_name}!",
        'shed_tail': f"{new_name} entrou atrás do substituto de {old_name}!",
    }
    messages = [notes[kind]]
    side = field.side(entering.side)
    if side.pop('healing_wish', None):
        combatant.current_hp, combatant.status = combatant.max_hp, ''
        messages.append(f"{new_name} foi envolvido pelo desejo de cura!")
    messages += entry_hazards(combatant, field)   # Spikes, Stealth Rock, Toxic Spikes, Sticky Web
    return combatant, messages


def _engine_switch_in(turn):
    """Função que o run_turn chama no meio do turno (Roar, U-turn, Baton Pass...)."""
    def switch_in(leaving_combatant, kind):
        leaving = turn.parts.get(id(leaving_combatant))
        if leaving is None:
            return None
        reserves = [p for p in roster(turn.battle, leaving.side)
                    if not p.active and p.current_hp > 0]
        if not reserves:
            return None
        choice = getattr(turn.rng, 'choice', random.choice)   # o FakeRng dos testes não tem choice
        entering = choice(reserves) if kind == 'drag' else reserves[0]
        foe = turn.field.fighters[2 if leaving.side == 1 else 1]
        return _switch(turn, leaving, leaving_combatant, entering, kind, foe)
    return switch_in


# ---------- resolver o turno ----------

def _resolve_turn(battle, rng=random):
    actives = _actives(battle)
    field = _field(battle)
    turn = _Turn(battle, field, rng)
    combatants = {}
    for side, participant in actives.items():
        combatant = _add_context(battle, to_combatant(participant), participant)
        combatant.side = side
        combatants[side] = combatant
        turn.register(participant, combatant)

    # 1. Trocas escolhidas pelos jogadores acontecem antes de qualquer golpe
    switched = set()
    for side in (1, 2):
        participant = actives[side]
        if participant.chosen_switch_id is None:
            continue
        entering = BattleParticipant.objects.select_related('species', 'captured_pokemon', 'player')             .get(pk=participant.chosen_switch_id)
        # HP antes = quem entra com o HP que tinha (antes de Spikes/Stealth Rock), para a animação
        hp_before = [combatants[1].current_hp, combatants[2].current_hp]
        hp_before[side - 1] = entering.current_hp
        new, messages = _switch(turn, participant, combatants[side], entering, 'switch',
                                combatants[2 if side == 1 else 1])
        combatants[side] = new
        actives[side] = entering
        switched.add(side)
        foe = actives[2 if side == 1 else 1]
        turn.record(kind='switch', attacker=entering, target=foe, switched_out=participant,
                    move_name=_display_name(entering), hit=True,
                    damage=max(0, entering.current_hp - new.current_hp),
                    target_hp_after=combatants[2 if side == 1 else 1].current_hp, messages=messages,
                    hp_before=hp_before, hp_after=[combatants[1].current_hp, combatants[2].current_hp])

    # 2. Golpes (quem trocou não ataca neste turno: golpe None)
    moves = {}
    for side in (1, 2):
        if side in switched:
            moves[side] = None
        else:
            moves[side] = _find_battle_move(combatants[side], actives[side].chosen_move)
    field.switch_in = _engine_switch_in(turn)
    events = run_turn(combatants[1], moves[1], combatants[2], moves[2], rng, field)
    _record_events(turn, events)

    # 3. Salva o estado de todo mundo que participou do turno
    fighters = field.fighters
    for pk, combatant in turn.combatants.items():
        participant = turn.parts[id(combatant)]
        participant.refresh_from_db(fields=['active'])
        _save_state(participant, combatant)
        if not participant.active:   # saiu de campo no meio do turno: perde estágios e efeitos
            participant.stat_stages, participant.volatile = {}, {}
        participant.chosen_move, participant.chosen_switch, participant.has_chosen = None, None, False
        participant.save(update_fields=['current_hp', 'stat_stages', 'status', 'sleep_turns',
                                        'pp_used', 'volatile', 'chosen_move', 'chosen_switch',
                                        'has_chosen'])
    # quem tinha escolhido e foi trocado antes do turno também precisa limpar a escolha
    battle.participants.filter(has_chosen=True).update(has_chosen=False, chosen_move=None,
                                                       chosen_switch=None)

    battle.field = field.to_dict()
    _after_faints(battle, fighters, field)


def _record_events(turn, events):
    """Transforma os eventos do motor em BattleAction (mesmo formato da batalha selvagem)."""
    from pokedex.models import Move
    moves_by_id = {}
    for event in events:
        attacker = turn.parts.get(id(event['attacker_ref']))
        target = turn.parts.get(id(event.get('target_ref')))
        if event['kind'] == 'residual' or target is None:
            target = attacker
        used = None
        if event['kind'] == 'move':
            move_id = getattr(event.get('move_used'), 'move_id', None)
            if move_id is not None and move_id not in moves_by_id:
                moves_by_id[move_id] = Move.objects.filter(pk=move_id).first()
            used = moves_by_id.get(move_id)
        switched_out = turn.parts.get(id(event['switch_out'])) if event['kind'] == 'switch' else None
        turn.record(kind=event['kind'], attacker=attacker, target=target, move=used,
                    move_name=event['move'] or (_display_name(attacker) if event['kind'] == 'switch' else ''),
                    hit=event['hit'], damage=event['damage'], critical=event['critical'],
                    effectiveness=event['effectiveness'], target_hp_after=event['target_hp'],
                    messages=event['messages'], hp_before=event['hp_before'],
                    hp_after=event['hp_after'], switched_out=switched_out)


def _after_faints(battle, fighters, field):
    """
    Depois do turno: quem desmaiou e tem reserva precisa escolher quem entra (pending_switch);
    quem desmaiou sem reserva perdeu. Os dois sem reserva = empate.
    """
    out, pending = [], []
    for side in (1, 2):
        if fighters[side].is_fainted:
            field.side(side)['fainted_last_turn'] = battle.turn + 1   # Retaliate
            (pending if bench_ready(battle, side) else out).append(side)
    battle.field = field.to_dict()
    battle.turn += 1
    battle.pending_switch = pending
    battle.turn_deadline = timezone.now() + timedelta(seconds=TURN_SECONDS)
    battle.save()
    if len(out) == 2:
        _finish(battle, None, 'draw')
    elif out:
        _finish(battle, 2 if out[0] == 1 else 1)


# ---------- escolher quem entra depois de um desmaio ----------

def choose_replacement(battle, perfil, participant_id, rng=random):
    """O pokemon do jogador desmaiou: ele escolhe quem entra (só reservas com HP)."""
    with transaction.atomic():
        battle = _lock(battle)
        side = side_of(battle, perfil)
        if side is None:
            raise PvpError('Você não está nessa batalha.')
        if side not in battle.pending_switch:
            raise PvpError('Você não precisa trocar agora.')
        actives = _actives(battle)
        fainted = actives[side]
        entering = _valid_reserve(battle, fainted, participant_id)
        foe = actives[2 if side == 1 else 1]
        field = _field(battle)
        turn = _Turn(battle, field, rng)
        turn.battle.turn = battle.turn - 1   # o log mostra a entrada junto com o turno do desmaio
        turn.order = (battle.actions.filter(turn=battle.turn - 1)
                      .order_by('-order').values_list('order', flat=True).first() or 0) + 1
        turn.register(fainted, to_combatant(fainted))
        foe_combatant = to_combatant(foe)
        new, messages = _switch(turn, fainted, turn.combatants[fainted.pk], entering, 'faint',
                                foe_combatant)
        hp = [new.current_hp, foe.current_hp] if side == 1 else [foe.current_hp, new.current_hp]
        start = [entering.current_hp, foe.current_hp] if side == 1 else [foe.current_hp, entering.current_hp]
        turn.record(kind='switch', attacker=entering, target=foe, switched_out=fainted,
                    move_name=_display_name(entering), hit=True,
                    damage=max(0, entering.current_hp - new.current_hp),
                    target_hp_after=foe.current_hp, messages=messages, hp_before=start, hp_after=hp)
        battle.turn += 1   # volta para o turno atual (turn.battle é o mesmo objeto)
        _save_state(entering, new)
        entering.save(update_fields=['current_hp', 'stat_stages', 'status', 'sleep_turns',
                                     'pp_used', 'volatile'])
        battle.field = field.to_dict()
        battle.pending_switch = [s for s in battle.pending_switch if s != side]
        if new.is_fainted:   # as armadilhas derrubaram quem entrou
            if bench_ready(battle, side):
                battle.pending_switch.append(side)
            else:
                battle.save()
                _finish(battle, 2 if side == 1 else 1)
                return
        battle.turn_deadline = timezone.now() + timedelta(seconds=TURN_SECONDS)
        battle.save()


# ---------- fim da batalha ----------

def waiting_on(battle):
    """Lados que ainda precisam agir agora (escolher golpe/troca ou quem entra)."""
    if battle.status != 'active':
        return []
    if battle.pending_switch:
        return list(battle.pending_switch)
    return [p.side for p in battle.participants.filter(active=True, has_chosen=False)]


def claim_timeout(battle, perfil):
    """O prazo do turno acabou e só o oponente não agiu: quem pediu vence por W.O."""
    with transaction.atomic():
        battle = _lock(battle)
        side = side_of(battle, perfil)
        if side is None:
            raise PvpError('Você não está nessa batalha.')
        if battle.turn_deadline is None or timezone.now() < battle.turn_deadline:
            raise PvpError('O tempo do oponente ainda não acabou.')
        waiting = waiting_on(battle)
        if side in waiting:
            raise PvpError('Faça sua jogada primeiro.')
        if not waiting:
            raise PvpError('O oponente já jogou.')
        _finish(battle, side, 'timeout')


def forfeit(battle, perfil):
    """Desistir: o oponente vence."""
    with transaction.atomic():
        battle = _lock(battle)
        side = side_of(battle, perfil)
        if side is None:
            raise PvpError('Você não está nessa batalha.')
        _finish(battle, 2 if side == 1 else 1, 'forfeit')


def _finish(battle, winner_side, reason=''):
    """
    Encerra o PvP: aposta (vencedor leva 2x, empate devolve), XP para quem entrou em campo
    e evolução. Sem desmaio no Centro Pokémon (decisão do usuário: PvP não conta).
    """
    battle.status, battle.winner_side, battle.end_reason = 'finished', winner_side, reason
    battle.pending_switch = []
    battle.save()
    players = {p.side: p.player for p in battle.participants.filter(position=1)
               .select_related('player')}
    if battle.wager:
        if winner_side is None:
            for player in players.values():
                add_coins(player, battle.wager)
        else:
            add_coins(players[winner_side], battle.wager * 2)
    if reason in ('forfeit', 'timeout') and battle.turn < MIN_TURNS_FOR_XP:
        return   # desistiu logo no começo: sem XP (evita farm com conta reserva)
    entered = [p for p in battle.participants.select_related('species', 'captured_pokemon', 'player')
               if p.entered]
    _award_experience(battle, entered, coins=False)
