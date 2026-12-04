"""
Auto-batalha (fase 6 do novo ciclo de jogo, PROJECT_CONTEXT seção 7.1).

A auto-batalha NÃO é uma simulação à parte: ela joga a batalha selvagem de verdade, turno a
turno, pelos mesmos serviços da batalha manual (services.choose_move e services.throw_ball).
Por isso vale tudo o que já existe: tipos e golpes, ordem da equipe, desmaio e troca,
XP, moedas, evolução e a pokelure (gasta 1 uso por encontro e se perde se a equipe desmaiar).
O golpe de cada turno é escolhido pela mesma IA do selvagem (battle.choose_best_move),
que é o que o simulate_battle também usa.

Configuração do jogador (AutoBattleSettings), com as raridades dos filtros do site:
    - Auto-parada: se o selvagem tiver uma raridade de espécie (ou de IV) marcada, a auto-batalha
      para ANTES de lutar e deixa essa batalha aberta para o jogador lutar no manual.
    - Auto-captura: para cada raridade de espécie (ou de IV), qual pokébola jogar.
      A auto-batalha enfraquece o selvagem e joga a pokébola quando:
        * a pokébola captura sempre (mítica), ou
        * o selvagem está com metade do HP ou menos, ou
        * o próximo golpe poderia derrubá-lo (para não desmaiar o pokémon que você quer).
      Se a pokébola escolhida acabou, usa a melhor pokébola MAIS FRACA que você tiver
      (nunca gasta uma mais cara que a escolhida). Sem nenhuma, só luta para vencer.
      Se as duas regras (espécie e IV) baterem, vale a pokébola melhor.
      Segurança: se quem está em campo é o último da equipe que pode lutar e está com metade
      do HP ou menos, ela para de jogar pokébolas e luta para vencer (perder a equipe inteira
      custaria a pokelure). Cada pokébola que falha dá um ataque de graça ao selvagem.
    - Parada vence captura: se o selvagem bate numa regra de parada, você luta no manual.

A rodada (run_auto) faz vários encontros seguidos e para quando: fez todos, uma regra de parada
bateu, a equipe inteira desmaiou ou não há selvagens. O resumo fica salvo em AutoBattleRun.
"""
import copy
import random

from pokedex.gacha import calcular_raridade_geral
from pokedex.models import EspeciePokemon, Move
from pokedex.team import next_ready
from shop.lures import active_lure, roll_wild_encounter
from shop.models import InventoryItem, Item

from .battle import MAX_TURNS, choose_best_move
from .damage import use_move
from .models import AutoBattleRun, AutoBattleSettings, Battle
from .services import (IV_KEYS, BattleError, battle_field, choose_move, flee, roll_wild_level,
                       start_wild_battle, throw_ball, to_combatant)
from .volatile import forced_move

# ⚠ Regras documentadas no PROJECT_CONTEXT_POKE_WARS.md (changelog da fase 6): se mudar, atualize o .md.
RARITY_ORDER = [key for key, _ in EspeciePokemon.RARIDADE_CHOICES]   # comum ... mitico
RARITY_LABELS = dict(EspeciePokemon.RARIDADE_CHOICES)
MAX_ENCOUNTERS = 20         # limite de encontros por clique (cada um roda vários turnos no servidor)
THROW_HP_FRACTION = 0.5     # joga a pokébola quando o selvagem tem metade do HP ou menos


# ---------- configuração ----------

def get_settings(perfil):
    settings, _ = AutoBattleSettings.objects.get_or_create(player=perfil)
    return settings


def save_settings(perfil, stop_species, stop_iv, capture_species, capture_iv, encounters):
    """Guarda a configuração, ignorando valores que não são raridades válidas."""
    settings = get_settings(perfil)
    settings.stop_species = [r for r in RARITY_ORDER if r in stop_species]
    settings.stop_iv = [r for r in RARITY_ORDER if r in stop_iv]
    settings.capture_species = {r: b for r, b in capture_species.items()
                                if r in RARITY_ORDER and b in RARITY_ORDER}
    settings.capture_iv = {r: b for r, b in capture_iv.items()
                           if r in RARITY_ORDER and b in RARITY_ORDER}
    settings.encounters = clamp_encounters(encounters)
    settings.save()
    return settings


def clamp_encounters(value):
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = 10
    return max(1, min(MAX_ENCOUNTERS, value))


# ---------- regras ----------

def wild_rarities(species, ivs):
    """(raridade da espécie, raridade geral dos IVs) do selvagem."""
    return species.raridade, calcular_raridade_geral({key: ivs.get(key, 0) for key in IV_KEYS})


def should_stop(settings, species_rarity, iv_rarity):
    return species_rarity in settings.stop_species or iv_rarity in settings.stop_iv


def capture_ball_rarity(settings, species_rarity, iv_rarity):
    """Raridade da pokébola que a regra de captura pede (a melhor das duas), ou None."""
    wanted = [settings.capture_species.get(species_rarity), settings.capture_iv.get(iv_rarity)]
    wanted = [rarity for rarity in wanted if rarity in RARITY_ORDER]
    return max(wanted, key=RARITY_ORDER.index) if wanted else None


def pick_ball(perfil, wanted_rarity):
    """
    A pokébola que será jogada: a escolhida, ou a melhor mais fraca que o jogador tiver.
    Nunca escolhe uma mais cara que a pedida. None = sem pokébola que sirva.
    """
    allowed = RARITY_ORDER[:RARITY_ORDER.index(wanted_rarity) + 1]
    owned = (InventoryItem.objects
             .filter(player=perfil, item__kind=Item.KIND_POKEBALL, item__rarity__in=allowed,
                     quantity__gt=0)
             .select_related('item'))
    balls = [entry.item for entry in owned]
    return max(balls, key=lambda ball: RARITY_ORDER.index(ball.rarity)) if balls else None


class _StrongestHit:
    """'Sorteio' sem azar para estimar o dano: acerta, dano máximo, sem crítico."""

    def random(self):
        return 0.999

    def randint(self, a, b):
        return a

    def uniform(self, a, b):
        return b

    def choice(self, seq):
        return seq[-1]


def could_knock_out(attacker, defender, move, field=None):
    """O golpe poderia derrubar o defensor neste turno? (testa numa cópia, sem mexer na batalha)"""
    attacker_copy, defender_copy = copy.deepcopy(attacker), copy.deepcopy(defender)
    # campo copiado também: o teste não pode mudar clima/telas da batalha de verdade
    field_copy = copy.copy(field) if field is not None else None
    if field_copy is not None:
        field_copy.sides = copy.deepcopy(field.sides)
        field_copy.rooms = dict(field.rooms)
        field_copy.random_move = None   # Metronome na simulação: não sorteia no banco
    use_move(attacker_copy, defender_copy, move, _StrongestHit(), field_copy)
    return defender_copy.is_fainted


def time_to_throw(ball, mine, wild, best_move, field=None):
    if ball.guaranteed_catch:
        return True
    if wild.current_hp <= wild.max_hp * THROW_HP_FRACTION:
        return True
    return could_knock_out(mine, wild, best_move, field)


# ---------- lutar uma batalha no automático ----------

def _last_one_in_danger(battle, perfil, mine, my_combatant):
    """Quem está em campo é o último que pode lutar e já perdeu metade do HP?"""
    if my_combatant.current_hp > my_combatant.max_hp * THROW_HP_FRACTION:
        return False
    used = battle.participants.filter(side=mine.side, captured_pokemon__isnull=False)
    return next_ready(perfil, exclude_ids=used.values_list('captured_pokemon_id', flat=True)) is None


def _active(battle):
    participants = list(battle.participants.filter(active=True).select_related('species', 'captured_pokemon'))
    mine = next(p for p in participants if p.side == 1)
    wild = next(p for p in participants if p.side == 2)
    return mine, wild


def auto_fight(battle, perfil, settings=None, rng=random):
    """
    Joga uma batalha selvagem já começada até o fim, no automático (com a regra de captura).
    Devolve o resumo do encontro (ver _summary).
    """
    if battle.mode != 'wild':
        # ⚠ Segurança: a IA nunca joga no lugar do jogador numa batalha PvP
        raise BattleError('A auto-batalha só funciona contra pokémon selvagens.')
    settings = settings or get_settings(perfil)
    mine, wild = _active(battle)
    wanted = capture_ball_rarity(settings, *wild_rarities(wild.species, wild.ivs))
    balls_thrown = []
    notes = []
    had_lure = active_lure(perfil) is not None

    for _ in range(MAX_TURNS):
        battle.refresh_from_db()
        if battle.status != 'active':
            break
        mine, wild = _active(battle)
        my_combatant, wild_combatant = to_combatant(mine), to_combatant(wild)
        if forced_move(my_combatant) is not None:
            # recarregando / 2º turno de golpe carregado / Outrage: não dá para jogar pokébola
            choose_move(battle, perfil, None, rng)
            continue
        field = battle_field(battle)
        best = choose_best_move(my_combatant, wild_combatant, rng, field)

        if wanted and _last_one_in_danger(battle, perfil, mine, my_combatant):
            notes.append('Parou de jogar pokébolas para não perder a equipe: lutou para vencer.')
            wanted = None
        if wanted:
            ball = pick_ball(perfil, wanted)
            if ball is None:
                notes.append('Sem pokébola para a captura automática: lutou para vencer.')
                wanted = None
            elif time_to_throw(ball, my_combatant, wild_combatant, best, field):
                throw_ball(battle, perfil, ball, rng)
                balls_thrown.append(ball.name)
                continue

        move = Move.objects.filter(pk=best.move_id).first() if best.move_id else None
        choose_move(battle, perfil, move, rng)
    else:
        battle.refresh_from_db()
        if battle.status == 'active':   # trava de segurança: ninguém desmaia (ex.: só golpes de status)
            flee(battle, perfil, force=True)   # force: nem Mean Look segura a trava de segurança
            notes.append(f'Ninguém desmaiou em {MAX_TURNS} turnos: fugiu.')

    battle.refresh_from_db()
    if (battle.status == 'finished' and battle.winner_side != 1
            and had_lure and active_lure(perfil) is None):
        notes.append('A pokelure se perdeu (a equipe inteira desmaiou).')
    return _summary(battle, balls_thrown=balls_thrown, notes=notes)


def _outcome(battle):
    if battle.status == 'captured':
        return 'captured'
    if battle.status == 'fled':
        return 'fled'
    if battle.status == 'ended':
        return 'ended'   # Roar/Whirlwind/Dragon Tail mandou o selvagem embora
    if battle.status == 'finished':
        return 'won' if battle.winner_side == 1 else 'lost'
    return 'stopped'   # ainda aberta: o jogador vai lutar no manual


OUTCOME_LABELS = {
    'won': 'Venceu', 'lost': 'Perdeu', 'captured': 'Capturou',
    'fled': 'Fugiu', 'ended': 'Selvagem saiu', 'stopped': 'Parou para você lutar',
}


def _summary(battle, balls_thrown=(), notes=()):
    """Um encontro da rodada, pronto para guardar em JSON e mostrar no resumo."""
    participants = list(battle.participants.select_related('species', 'captured_pokemon')
                        .order_by('side', 'position'))
    wild = next(p for p in participants if p.side == 2)
    species_rarity, iv_rarity = wild_rarities(wild.species, wild.ivs)
    outcome = _outcome(battle)

    team = []
    for participant in participants:
        if participant.side != 1 or participant.captured_pokemon is None:
            continue
        captured = participant.captured_pokemon
        team.append({
            'name': captured.apelido or participant.species.nome,
            'xp': participant.xp_gained,
            'level_up': participant.level_after if (participant.level_after or 0) > (participant.level_before or 0) else None,
            'fainted': participant.current_hp <= 0,
            'evolved_to': [step['para']['nome'] for step in participant.evolution or []],
        })

    return {
        'battle_id': battle.pk,
        'species': wild.species.nome,
        'sprite': wild.species.sprite,   # GIF animado se houver (EspeciePokemon.sprite)
        'level': wild.level,
        'species_rarity': species_rarity,
        'species_rarity_label': RARITY_LABELS[species_rarity],
        'iv_rarity': iv_rarity,
        'iv_rarity_label': RARITY_LABELS[iv_rarity],
        'outcome': outcome,
        'outcome_label': OUTCOME_LABELS[outcome],
        'turns': battle.turn,
        'coins': sum(p.coins_gained for p in participants),
        'xp': sum(member['xp'] for member in team),
        'team': team,
        'balls': list(balls_thrown),
        'caught_id': battle.caught_pokemon_id,
        'lure': battle.lure.name if battle.lure_id else '',
        'notes': list(notes),
    }


# ---------- rodada com vários encontros ----------

def active_battle(perfil):
    return Battle.objects.filter(status='active', participants__player=perfil).first()


def run_auto(perfil, encounters=None, rng=random):
    """
    Faz vários encontros selvagens seguidos no automático e salva o resumo (AutoBattleRun).
    Levanta BattleError se já existe uma batalha em andamento ou se ninguém da equipe pode lutar.
    """
    settings = get_settings(perfil)
    encounters = clamp_encounters(encounters if encounters is not None else settings.encounters)
    if active_battle(perfil) is not None:
        raise BattleError('Você já tem uma batalha em andamento. Termine-a (ou use AUTO nela) antes.')
    if next_ready(perfil) is None:
        raise BattleError('Ninguém da sua equipe pode lutar. Monte a equipe ou cure-a no Centro Pokémon.')

    run = AutoBattleRun(player=perfil, requested=encounters)
    results = []
    reason = 'done'
    for _ in range(encounters):
        lead = next_ready(perfil)
        if lead is None:
            reason = 'team_fainted'
            break
        species, ivs, lure = roll_wild_encounter(perfil, rng)
        if species is None:
            reason = 'no_wild'
            break
        battle = start_wild_battle(perfil, lead, species, roll_wild_level(lead.nivel, rng), ivs, lure=lure)

        if should_stop(settings, *wild_rarities(species, ivs)):
            results.append(_summary(battle))
            run.stopped_battle = battle
            reason = 'stop_rule'
            break

        result = auto_fight(battle, perfil, settings, rng)
        results.append(result)
        if result['outcome'] == 'lost':
            reason = 'team_fainted'
            break

    run.results = results
    run.stop_reason = reason
    run.save()
    return run
