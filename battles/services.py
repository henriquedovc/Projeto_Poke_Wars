"""
Regras de negócio da batalha salva no banco (camada entre as views e os models).

Fluxo de uma batalha contra selvagem:
    1. start_wild_battle(...)        -> cria Battle + 2 participantes
    2. choose_move(battle, perfil, move)
         - grava o golpe escolhido pelo jogador
         - a IA escolhe o golpe do selvagem
         - quando todos escolheram, resolve o turno (resolve_turn)
    3. repete o passo 2 até a batalha acabar (status 'finished')
    Equipe (fase 4): quando o pokemon do jogador desmaia, ele fica desmaiado até ser curado
    no Centro Pokémon (pokedex/team.py) e o próximo da equipe entra sozinho (_send_next).
    A batalha só é perdida quando não sobra ninguém da equipe para entrar.
    Em vez de um golpe, o jogador pode jogar uma pokébola (throw_ball): se capturar,
    a batalha acaba (status 'captured'); se falhar, perde a vez e só o selvagem ataca.

Estado salvo entre os turnos (motor completo de golpes):
    - BattleParticipant.volatile: confusão, Leech Seed, golpe carregando, Substitute...
      (battles/volatile.py). Some quando o pokemon sai (o próximo da equipe entra limpo).
    - Battle.field: clima, terreno, Trick Room, telas, armadilhas (battles/field.py).
    - Golpe obrigatório (2º turno do Solar Beam/Fly, recarga do Hyper Beam, Outrage...):
      o jogador não escolhe; choose_move ignora o golpe enviado e o motor usa o obrigatório.
    - Golpes bloqueados (Disable, Taunt, Encore...) levantam BattleError com o motivo.
    - Roar/Whirlwind/Teleport/Dragon Tail podem encerrar a batalha: status 'ended'
      (selvagem soprado/fugiu, sem XP) ou 'fled' (Teleport do jogador).

No PvP será igual: o turno só é resolvido quando os dois jogadores escolheram.
"""
import copy
import random

from django.db import transaction
from django.db.models import F

from jogadores.models import PerfilJogador
from pokedex.evolution import evoluir
from pokedex.gacha import sortear_ivs
from pokedex.models import PokemonCapturado
from pokedex.services import equipar_golpes_iniciais
from pokedex.models import Move
from pokedex.team import add_to_team_if_room, faint, next_ready, team
from shop.economy import add_coins, battle_coins
from shop.lures import LURE_COOLDOWN_MINUTES, lose_lure
from shop.models import InventoryItem, Item

from .battle import STRUGGLE, choose_best_move, run_turn
from .capture import catch_chance
from .combatant import (_to_battle_move, apply_volatile_overrides, combatant_from_captured,
                        combatant_from_species)
from .field import Field
from .move_data import NOT_CALLABLE
from .volatile import can_escape, entry_hazards, forced_move, forced_reason, move_restriction
from .experience import battle_xp, grant_experience, xp_for_level
from .models import Battle, BattleAction, BattleParticipant

# ⚠ Mesma lista em shop/lures.py e pokedex/starter.py (nomes dos campos de IV): mude nos três.
IV_KEYS = ('iv_hp', 'iv_ataque', 'iv_defesa',
           'iv_ataque_especial', 'iv_defesa_especial', 'iv_velocidade')


# O selvagem aparece num nível parecido com o do seu pokemon: de 2 abaixo até 1 acima.
WILD_LEVEL_RANGE = (-2, 1)


def roll_wild_level(lead_level, rng=random):
    """Nível do selvagem a partir do nível de quem abre a batalha (nunca menos que 1)."""
    return max(1, lead_level + rng.randint(*WILD_LEVEL_RANGE))


class BattleError(Exception):
    """Erro de regra da batalha (ex.: golpe que o pokemon não conhece). A view mostra a mensagem."""


# ---------- criar a batalha ----------

def start_wild_battle(perfil, captured_pokemon, wild_species, wild_level, wild_ivs=None, lure=None):
    """
    Cria uma batalha 1v1: pokemon do jogador (lado 1) contra um selvagem (lado 2).
    Sem wild_ivs, o selvagem ganha IVs sorteados de 0 a 31, como no gacha.
    lure = pokelure que atraiu o selvagem (só para mostrar na tela; o sorteio é em shop/lures.py).
    """
    if captured_pokemon.jogador_id != perfil.pk:
        raise BattleError("Esse pokemon não é seu.")
    if captured_pokemon.desmaiado:
        raise BattleError("Esse pokemon está desmaiado. Cure-o no Centro Pokémon.")

    if wild_ivs is None:
        wild_ivs = sortear_ivs()
    player_ivs = {key: getattr(captured_pokemon, key) for key in IV_KEYS}

    with transaction.atomic():
        # ⚠ Trava a linha do jogador antes de conferir: dois cliques (ou duas abas) ao mesmo tempo
        #   não conseguem abrir duas batalhas. O PvP (pvp.accept_challenge) trava a mesma linha.
        PerfilJogador.objects.select_for_update().filter(pk=perfil.pk).first()
        if Battle.objects.filter(status='active', participants__player=perfil).exists():
            raise BattleError("Você já tem uma batalha em andamento.")
        battle = Battle.objects.create(mode='wild', lure=lure)
        _create_participant(battle, side=1, species=captured_pokemon.especie,
                            level=captured_pokemon.nivel, ivs=player_ivs,
                            player=perfil, captured_pokemon=captured_pokemon)
        _create_participant(battle, side=2, species=wild_species,
                            level=wild_level, ivs=wild_ivs)
    return battle


def _create_participant(battle, side, species, level, ivs, player=None, captured_pokemon=None,
                        position=1):
    participant = BattleParticipant(battle=battle, side=side, position=position, species=species,
                                    level=level, ivs=ivs, player=player,
                                    captured_pokemon=captured_pokemon, current_hp=0)
    participant.current_hp = to_combatant(participant).max_hp   # começa com HP cheio
    participant.save()
    return participant


# ---------- participante <-> Combatant ----------

def to_combatant(participant):
    """Monta a ficha de batalha (Combatant) a partir do que está salvo no banco."""
    if participant.captured_pokemon is not None:
        combatant = combatant_from_captured(participant.captured_pokemon)
        captured = participant.captured_pokemon
        if captured.nivel != participant.level or captured.especie_id != participant.species_id:
            # O pokemon subiu de nível (ou evoluiu) no fim desta batalha: a ficha da batalha
            # continua como ela começou (espécie, status e HP máximo daquele nível).
            same_level = combatant_from_species(participant.species, participant.level, participant.ivs)
            same_level.name = captured.apelido or participant.species.nome
            same_level.moves = combatant.moves
            combatant = same_level
    else:
        combatant = combatant_from_species(participant.species, participant.level, participant.ivs)
    combatant.side = participant.side
    if participant.pk:   # já existe no banco: usa o estado salvo, não o de começo de batalha
        combatant.current_hp = participant.current_hp
        combatant.stages = dict(participant.stat_stages or {})
        combatant.status = participant.status
        combatant.sleep_turns = participant.sleep_turns
        combatant.pp_used = dict(participant.pp_used or {})
        combatant.volatile = copy.deepcopy(participant.volatile or {})
        apply_volatile_overrides(combatant)   # Transform, Mimic, Soak, Power Trick...
    return combatant


def _add_context(combatant, participant, battle):
    """
    Informações da equipe que alguns golpes usam (não ficam salvas na ficha):
    can_switch (Healing Wish, Lunar Dance), party_attacks (Beat Up) e fainted_allies (Last Respects).
    """
    if participant.player is None:
        combatant.party_attacks = [participant.species.ataque_base]
        return combatant
    used = battle.participants.filter(side=participant.side, captured_pokemon__isnull=False)
    combatant.can_switch = next_ready(
        participant.player, exclude_ids=used.values_list('captured_pokemon_id', flat=True)) is not None
    combatant.party_attacks = [p.especie.ataque_base for p in team(participant.player)
                               if not p.desmaiado or p.pk == participant.captured_pokemon_id]
    combatant.fainted_allies = (battle.participants.filter(side=participant.side, current_hp=0)
                                .exclude(pk=participant.pk).count())
    return combatant


def _move_lookup(name):
    """Busca um golpe pelo nome no banco (Copycat, Mirror Move, Nature Power...)."""
    move = Move.objects.filter(nome=name).first()
    return _to_battle_move(move) if move else None


def _random_move():
    """Golpe sorteado para o Metronome (sem os que ele não pode chamar)."""
    move = Move.objects.exclude(nome__in=NOT_CALLABLE).order_by('?').first()
    return _to_battle_move(move) if move else None


def battle_field(battle):
    """Campo da batalha (clima, terreno, telas...) a partir do que está salvo."""
    field = Field(battle.field)
    field.turn = battle.turn
    field.move_lookup = _move_lookup
    field.random_move = _random_move
    return field


# Chaves do volatile que só valem durante o turno e não devem ser salvas
def _clean_volatile(volatile):
    return {key: value for key, value in volatile.items() if value not in (None, False, 0, {}, [])}


def _save_state(participant, combatant):
    """Guarda no banco o que mudou durante o turno."""
    participant.current_hp = combatant.current_hp
    participant.stat_stages = {k: v for k, v in combatant.stages.items() if v}
    participant.status = combatant.status
    participant.sleep_turns = combatant.sleep_turns
    participant.pp_used = combatant.pp_used
    participant.volatile = _clean_volatile(combatant.volatile)


def _find_battle_move(combatant, move):
    """
    Acha, entre os golpes que o pokemon conhece, o golpe com aquele id.
    Sem golpe (None): usa o golpe obrigatório, se houver, ou o Struggle.
    """
    if move is None:
        return forced_move(combatant) or STRUGGLE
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

        participants = _active_participants(battle)
        mine = next((p for p in participants if p.player_id == perfil.pk), None)
        if mine is None:
            raise BattleError("Você não está nessa batalha.")

        combatant = to_combatant(mine)
        opponent = next((p for p in participants if p.side != mine.side), None)
        foe = to_combatant(opponent) if opponent is not None else None
        field = battle_field(battle)
        if forced_move(combatant) is not None:
            move = None   # golpe obrigatório (carregando, recarregando, Outrage...): o motor escolhe
        else:
            if move is None and combatant.usable_moves(foe, field):
                raise BattleError("Escolha um golpe.")
            if move is not None:
                battle_move = _find_battle_move(combatant, move)   # levanta erro se não conhecer
                if combatant.pp_left(battle_move) == 0:
                    raise BattleError(f"{move.nome.replace('-', ' ')} está sem PP.")
                reason = move_restriction(combatant, battle_move, foe, field)
                if reason:
                    raise BattleError(reason)
        mine.chosen_move = move
        mine.save(update_fields=['chosen_move'])

        for participant in participants:
            if participant.is_ai:
                _choose_ai_move(participant, participants, rng, field)

        if any(p.player_id is not None and p.chosen_move_id is None and _has_moves(p)
               and forced_move(to_combatant(p)) is None and p.pk != mine.pk
               for p in participants):
            return []   # PvP: ainda falta o outro jogador
        return resolve_turn(battle, participants, rng)


def _active_participants(battle):
    """Quem está em campo agora (um de cada lado). Os que já desmaiaram ficam de fora."""
    return list(battle.participants.filter(active=True).select_related('species', 'captured_pokemon'))


def _all_participants(battle):
    return list(battle.participants.select_related('species', 'captured_pokemon', 'player'))


def _has_moves(participant):
    """Tem golpe com PP? (sem nenhum, o pokemon usa Struggle e não precisa escolher)"""
    return bool(to_combatant(participant).usable_moves())


def _choose_ai_move(participant, participants, rng, field=None):
    opponent = next(p for p in participants if p.side != participant.side)
    best = choose_best_move(to_combatant(participant), to_combatant(opponent), rng, field)
    # golpe obrigatório (recarga) ou Struggle não têm Move no banco: fica vazio e o motor resolve
    participant.chosen_move_id = best.move_id if forced_move(to_combatant(participant)) is None else None
    participant.save(update_fields=['chosen_move'])


def resolve_turn(battle, participants, rng=random, player_skips=False, first_order=1):
    """
    Executa o turno com os golpes escolhidos, salva HP, histórico e o resultado.
    player_skips=True: o lado 1 já gastou a vez (jogou pokébola), só o lado 2 ataca.
    """
    side1 = next(p for p in participants if p.side == 1)
    side2 = next(p for p in participants if p.side == 2)
    c1, c2 = to_combatant(side1), to_combatant(side2)
    _add_context(c1, side1, battle)
    _add_context(c2, side2, battle)
    field = battle_field(battle)
    move1 = None if player_skips else _find_battle_move(c1, side1.chosen_move)
    move2 = _find_battle_move(c2, side2.chosen_move)

    events = run_turn(c1, move1, c2, move2, rng, field)

    moves_by_id = {}
    actions = []
    for order, event in enumerate(events, start=first_order):
        attacker = side1 if event['attacker_is_player'] else side2
        if event['kind'] == 'residual':
            target = attacker   # queimadura/veneno/Leech Seed: o próprio pokemon perde HP
        else:
            target = side2 if attacker is side1 else side1
        used = None
        if event['kind'] == 'move':
            # o golpe que de fato saiu (Encore, golpe obrigatório e Metronome podem mudar)
            move_id = getattr(event.get('move_used'), 'move_id', None)
            if move_id is not None and move_id not in moves_by_id:
                moves_by_id[move_id] = Move.objects.filter(pk=move_id).first()
            used = moves_by_id.get(move_id)
        actions.append(BattleAction.objects.create(
            battle=battle, turn=battle.turn, order=order, kind=event['kind'],
            attacker=attacker, target=target, move=used, move_name=event['move'],
            hit=event['hit'], damage=event['damage'], critical=event['critical'],
            effectiveness=event['effectiveness'], target_hp_after=event['target_hp'],
            messages=event['messages'], hp_before=event['hp_before'], hp_after=event['hp_after'],
        ))

    for participant, combatant in ((side1, c1), (side2, c2)):
        _save_state(participant, combatant)
        participant.chosen_move = None
        participant.save(update_fields=['current_hp', 'stat_stages', 'status', 'sleep_turns',
                                        'pp_used', 'volatile', 'chosen_move'])

    if c1.is_fainted and side1.captured_pokemon is not None:
        faint(side1.captured_pokemon)   # fica de fora até ser curado no Centro Pokémon
        field.side(1)['fainted_last_turn'] = battle.turn + 1   # Retaliate no próximo turno

    outcome = field.outcome
    battle.field = field.to_dict()
    if outcome and not c2.is_fainted:
        # Roar, Whirlwind, Dragon Tail ou Teleport encerraram a batalha (sem XP nem moedas)
        battle.status = outcome['status']
        battle.save()
        return actions

    if c2.is_fainted:
        battle.status, battle.winner_side = 'finished', 1
    elif c1.is_fainted:
        switch = _send_next(battle, side1, side2, order=first_order + len(actions), field=field)
        battle.field = field.to_dict()
        if switch is None:   # ninguém da equipe sobrou: perdeu
            battle.status, battle.winner_side = 'finished', 2
            lost = _lose_lure(battle, side1, side2, order=first_order + len(actions))
            if lost is not None:
                actions.append(lost)
        else:
            actions.extend(switch)
            battle.turn += 1
    else:
        battle.turn += 1
    battle.save()

    if battle.status == 'finished':
        _award_experience(battle, _all_participants(battle))
    return actions


def _send_next(battle, fainted_participant, wild, order, field=None):
    """
    O pokemon do jogador desmaiou: entra o próximo da equipe (na ordem escolhida) que não
    está desmaiado e ainda não batalhou nesta batalha. Devolve a lista de BattleAction
    ('switch' e, se houver armadilhas no lado do jogador, um 'info' com Spikes/Stealth Rock...)
    ou None se não sobrou ninguém.
    """
    if fainted_participant.player is None:
        return None
    used = battle.participants.filter(side=fainted_participant.side,
                                      captured_pokemon__isnull=False)
    pokemon = next_ready(fainted_participant.player,
                         exclude_ids=used.values_list('captured_pokemon_id', flat=True))
    if pokemon is None:
        return None

    fainted_participant.active = False
    fainted_participant.save(update_fields=['active'])
    position = max(used.values_list('position', flat=True), default=0) + 1
    newcomer = _create_participant(
        battle, side=fainted_participant.side, species=pokemon.especie, level=pokemon.nivel,
        ivs={key: getattr(pokemon, key) for key in IV_KEYS},
        player=fainted_participant.player, captured_pokemon=pokemon, position=position,
    )
    old_name = _display_name(fainted_participant)
    new_name = _display_name(newcomer)
    hp_now = [newcomer.current_hp, wild.current_hp]
    actions = [BattleAction.objects.create(
        battle=battle, turn=battle.turn, order=order, kind='switch',
        attacker=newcomer, target=wild, move_name=new_name, hit=True,
        target_hp_after=wild.current_hp, messages=[f"{old_name} desmaiou! Vai, {new_name}!"],
        hp_before=hp_now, hp_after=hp_now,
    )]

    # Armadilhas do lado do jogador (Spikes, Stealth Rock...) pegam quem acabou de entrar
    if field is not None:
        side = field.side(newcomer.side)
        notes = []
        if side.pop('healing_wish', None):
            notes.append(f"{new_name} foi envolvido pelo desejo de cura!")
        combatant = to_combatant(newcomer)
        notes += entry_hazards(combatant, field)
        if notes:
            _save_state(newcomer, combatant)
            newcomer.save(update_fields=['current_hp', 'stat_stages', 'status', 'sleep_turns',
                                         'pp_used', 'volatile'])
            actions.append(BattleAction.objects.create(
                battle=battle, turn=battle.turn, order=order + 1, kind='residual',
                attacker=newcomer, target=newcomer, move_name=new_name, hit=True,
                damage=hp_now[0] - newcomer.current_hp, target_hp_after=newcomer.current_hp,
                messages=notes, hp_before=hp_now, hp_after=[newcomer.current_hp, wild.current_hp],
            ))
    return actions


def _lose_lure(battle, player_side, wild, order):
    """
    A equipe inteira desmaiou numa batalha selvagem: se havia pokelure ativa, ela se perde
    e começa o cooldown (shop/lures.py). Devolve a BattleAction 'info' com o aviso, ou None.
    """
    if battle.mode != 'wild' or player_side.player is None:
        return None
    lost = lose_lure(player_side.player)
    if lost is None:
        return None
    hp_now = [player_side.current_hp, wild.current_hp]
    return BattleAction.objects.create(
        battle=battle, turn=battle.turn, order=order, kind='info',
        attacker=player_side, target=wild, move_name=lost.name, hit=True,
        target_hp_after=wild.current_hp,
        messages=[f"Sua {lost.name} se perdeu! Espere {LURE_COOLDOWN_MINUTES} minutos "
                  f"para ativar outra pokelure."],
        hp_before=hp_now, hp_after=hp_now,
    )


def _display_name(participant):
    captured = participant.captured_pokemon
    return captured.apelido if captured and captured.apelido else participant.species.nome


def _award_experience(battle, participants, coins=True):
    """
    No fim da batalha, cada pokemon de jogador que entrou em campo ganha XP e evolui se puder.
    XP de vitória só para quem venceu de pé; quem perdeu ou desmaiou no caminho ganha o XP
    menor (como na derrota), para uma equipe fraca não ficar presa sem evoluir.
    O pokemon em campo no fim de uma vitória contra selvagem também ganha moedas (perder ou fugir = 0).
    Capturar conta como vitória para o XP (como nos jogos atuais), mas não dá moedas (coins=False).
    """
    for participant in participants:
        if participant.captured_pokemon is None:
            continue   # selvagem não ganha XP
        opponent = next(p for p in participants if p.side != participant.side and p.active)
        won_battle = participant.side == battle.winner_side
        won = won_battle and participant.current_hp > 0
        xp = battle_xp(opponent.species, opponent.level, won=won)
        level_before, level_after = grant_experience(participant.captured_pokemon, xp)
        participant.xp_gained = xp
        participant.level_before = level_before
        participant.level_after = level_after
        participant.evolution = evoluir(participant.captured_pokemon)
        if (coins and won_battle and participant.active and battle.mode == 'wild'
                and participant.player is not None):
            participant.coins_gained = battle_coins(opponent.species, opponent.level)
            add_coins(participant.player, participant.coins_gained)
        participant.save(update_fields=['xp_gained', 'level_before', 'level_after', 'evolution',
                                        'coins_gained'])


def flee(battle, perfil, force=False):
    """
    Fugir da batalha selvagem. Sempre funciona, a não ser que o pokemon esteja preso
    (Mean Look, Wrap, Ingrain...: ver volatile.can_escape). force=True ignora isso
    (só a trava de segurança da auto-batalha usa).
    """
    original = battle
    with transaction.atomic():
        # relê travando: um golpe resolvido ao mesmo tempo não é "desfeito" pela fuga
        battle = Battle.objects.select_for_update().get(pk=battle.pk)
        if battle.mode != 'wild' or battle.status != 'active':
            raise BattleError("Não dá para fugir dessa batalha.")
        mine = battle.participants.filter(player=perfil, active=True).select_related(
            'species', 'captured_pokemon').first()
        if mine is None:
            raise BattleError("Você não está nessa batalha.")
        able, reason = can_escape(to_combatant(mine), battle_field(battle))
        if not able and not force:
            raise BattleError(reason)
        battle.status = 'fled'
        battle.save(update_fields=['status', 'updated_at'])
    original.status = 'fled'   # quem chamou continua com o objeto antigo: deixa ele em dia também


# ---------- pokébola ----------

def throw_ball(battle, perfil, ball, rng=random):
    """
    O jogador joga uma pokébola (gasta 1 do inventário) no selvagem.
    - Capturou: o selvagem vira um PokemonCapturado do jogador (mesma espécie, nível e IVs),
      a batalha acaba como 'captured' e o pokemon do jogador ganha XP de vitória (sem moedas).
    - Escapou: o jogador perde a vez e o selvagem ataca (dá para tentar de novo no próximo turno).
    Devolve a lista de BattleAction do turno (a primeira é a da pokébola).
    """
    if ball.kind != Item.KIND_POKEBALL:
        raise BattleError("Isso não é uma pokébola.")
    with transaction.atomic():
        battle = Battle.objects.select_for_update().get(pk=battle.pk)
        if battle.status != 'active':
            raise BattleError("Essa batalha já terminou.")
        if battle.mode != 'wild':
            raise BattleError("Só dá para capturar pokémon selvagens.")

        participants = _active_participants(battle)
        mine = next((p for p in participants if p.player_id == perfil.pk), None)
        if mine is None:
            raise BattleError("Você não está nessa batalha.")
        wild = next(p for p in participants if p.side != mine.side)
        my_combatant = to_combatant(mine)
        if forced_move(my_combatant) is not None:
            raise BattleError(f"{my_combatant.name} {forced_reason(my_combatant)}: "
                              "não dá para usar a bolsa agora.")

        used = (InventoryItem.objects
                .filter(player=perfil, item=ball, quantity__gte=1)
                .update(quantity=F('quantity') - 1))
        if not used:
            raise BattleError(f"Você não tem {ball.name}.")

        wild_combatant = to_combatant(wild)
        max_hp = wild_combatant.max_hp
        chance = catch_chance(wild.species.capture_rate, ball, wild.current_hp, max_hp)
        # Selvagem fora de alcance (Fly, Dig, Dive...): a pokébola erra, como nos jogos
        out_of_reach = bool(wild_combatant.volatile.get('invulnerable'))
        caught = not out_of_reach and (ball.guaranteed_catch or rng.random() < chance)
        hp_now = [mine.current_hp, wild.current_hp]

        messages = [f"Você jogou uma {ball.name}!"]
        if out_of_reach:
            messages.append(f"{wild.species.nome} está fora de alcance! A pokébola errou.")
        elif caught:
            messages.append(f"Peguei! {wild.species.nome} foi capturado!")
        else:
            messages.append(f"Ah, não! {wild.species.nome} escapou da pokébola!")
        action = BattleAction.objects.create(
            battle=battle, turn=battle.turn, order=1, kind='capture',
            attacker=mine, target=wild, move_name=ball.name, hit=caught,
            target_hp_after=wild.current_hp, messages=messages,
            hp_before=hp_now, hp_after=hp_now,
        )

        if caught:
            battle.caught_pokemon = _catch(perfil, wild)
            battle.status, battle.winner_side = 'captured', 1
            battle.save()
            _award_experience(battle, _all_participants(battle), coins=False)
            return [action]

        # Escapou: perdeu a vez, só o selvagem ataca
        for participant in participants:
            if participant.is_ai:
                _choose_ai_move(participant, participants, rng, battle_field(battle))
        mine.chosen_move = None
        mine.save(update_fields=['chosen_move'])
        return [action] + resolve_turn(battle, participants, rng, player_skips=True, first_order=2)


def _catch(perfil, wild):
    """Cria o pokemon capturado a partir do selvagem (mesma espécie, nível e IVs)."""
    ivs = {key: wild.ivs.get(key, 0) for key in IV_KEYS}
    pokemon = PokemonCapturado.objects.create(
        jogador=perfil, especie=wild.species, nivel=wild.level,
        experiencia=xp_for_level(wild.level), **ivs,
    )
    equipar_golpes_iniciais(pokemon)
    add_to_team_if_room(pokemon)
    return pokemon
