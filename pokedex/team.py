"""
Equipe e Centro Pokémon (fase 4 do novo ciclo de jogo, PROJECT_CONTEXT seção 7.1).

Regras:
- A equipe tem até 6 pokémon. PokemonCapturado.posicao_equipe = ordem de entrada na
  batalha (1 entra primeiro). Vazio = o pokémon está só na coleção.
- Na batalha selvagem, quando o pokémon ativo desmaia, entra o próximo da ordem que
  ainda não desmaiou (battles/services.py). Perder = a equipe inteira desmaiou.
- Pokémon desmaiado não batalha até ser curado no Centro Pokémon:
    grátis depois de 10 minutos (desmaiado_ate passa e ele volta sozinho)
    ou na hora por 20 + 1 moeda por nível.
- Pokémon novo (inicial, captura com pokébola, gacha) entra na equipe se tiver vaga.
- Fase 6: auto_select_team monta a equipe com os 6 não desmaiados de maior soma de status.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from battles.stats import calculate_hp, calculate_stat
from shop.economy import ShopError, spend_coins

from .models import PokemonCapturado

# ⚠ Valores aprovados no PROJECT_CONTEXT_POKE_WARS.md (7.1 e fase 4): se mudar, atualize o .md.
TEAM_SIZE = 6
FREE_HEAL_MINUTES = 10
HEAL_BASE_COST = 20
HEAL_COST_PER_LEVEL = 1


class TeamError(Exception):
    """Erro de regra da equipe ou do Centro Pokémon. A view mostra a mensagem."""


# ---------- equipe ----------

def team(perfil):
    """Pokémon da equipe, na ordem de entrada."""
    return (PokemonCapturado.objects
            .filter(jogador=perfil, posicao_equipe__isnull=False)
            .select_related('especie').order_by('posicao_equipe'))


def add_to_team(pokemon):
    """Coloca o pokémon no fim da equipe."""
    if pokemon.posicao_equipe is not None:
        raise TeamError('Esse pokémon já está na equipe.')
    with transaction.atomic():
        members = PokemonCapturado.objects.select_for_update().filter(
            jogador_id=pokemon.jogador_id, posicao_equipe__isnull=False)
        if members.count() >= TEAM_SIZE:
            raise TeamError(f'A equipe já tem {TEAM_SIZE} pokémon. Tire um antes de colocar outro.')
        last = members.aggregate(last=Max('posicao_equipe'))['last'] or 0
        pokemon.posicao_equipe = last + 1
        pokemon.save(update_fields=['posicao_equipe'])


def add_to_team_if_room(pokemon):
    """Pokémon novo: entra na equipe se tiver vaga (senão, fica só na coleção)."""
    try:
        add_to_team(pokemon)
        return True
    except TeamError:
        return False


def remove_from_team(pokemon):
    """Tira o pokémon da equipe e fecha o buraco na ordem."""
    if pokemon.posicao_equipe is None:
        raise TeamError('Esse pokémon não está na equipe.')
    with transaction.atomic():
        pokemon.posicao_equipe = None
        pokemon.save(update_fields=['posicao_equipe'])
        renumber_team(pokemon.jogador_id)


def move_in_team(pokemon, direction):
    """Troca o pokémon de lugar com o vizinho: direction -1 = sobe (entra antes), +1 = desce."""
    if pokemon.posicao_equipe is None:
        raise TeamError('Esse pokémon não está na equipe.')
    members = list(team(pokemon.jogador))
    index = next(i for i, p in enumerate(members) if p.pk == pokemon.pk)
    other = index + direction
    if not 0 <= other < len(members):
        return   # já é o primeiro (ou o último): nada a fazer
    members[index], members[other] = members[other], members[index]
    with transaction.atomic():
        for position, member in enumerate(members, start=1):
            PokemonCapturado.objects.filter(pk=member.pk).update(posicao_equipe=position)
    pokemon.refresh_from_db(fields=['posicao_equipe'])


def renumber_team(player_id):
    """Refaz a ordem da equipe (1, 2, 3...) sem buracos, mantendo quem entra antes."""
    members = (PokemonCapturado.objects
               .filter(jogador_id=player_id, posicao_equipe__isnull=False)
               .order_by('posicao_equipe'))
    for position, member in enumerate(members, start=1):
        if member.posicao_equipe != position:
            PokemonCapturado.objects.filter(pk=member.pk).update(posicao_equipe=position)


def next_ready(perfil, exclude_ids=()):
    """Primeiro da equipe que pode batalhar (não desmaiado), pulando os de exclude_ids."""
    now = timezone.now()
    for pokemon in team(perfil).exclude(pk__in=list(exclude_ids)):
        if pokemon.desmaiado_ate is None or pokemon.desmaiado_ate <= now:
            return pokemon
    return None


# ---------- desmaio e Centro Pokémon ----------

def faint(pokemon, now=None):
    """Marca o pokémon como desmaiado: fica de fora até a cura (grátis em 10 minutos)."""
    now = now or timezone.now()
    pokemon.desmaiado_ate = now + timedelta(minutes=FREE_HEAL_MINUTES)
    pokemon.save(update_fields=['desmaiado_ate'])


def fainted(perfil):
    """Pokémon do jogador que ainda estão desmaiados (a cura grátis ainda não chegou)."""
    return (PokemonCapturado.objects
            .filter(jogador=perfil, desmaiado_ate__gt=timezone.now())
            .select_related('especie').order_by('posicao_equipe', 'desmaiado_ate'))


def heal_cost(pokemon):
    return HEAL_BASE_COST + HEAL_COST_PER_LEVEL * pokemon.nivel


def heal_now(perfil, pokemons):
    """
    Cura na hora, pagando 20 + 1 moeda por nível de cada pokémon.
    Tudo ou nada: se faltar moeda, ninguém é curado. Devolve quanto custou.
    """
    if any(p.jogador_id != perfil.pk for p in pokemons):
        raise TeamError('Esse pokémon não é seu.')
    asked = pokemons
    with transaction.atomic():
        # ⚠ Relê travando e só fica com quem AINDA está desmaiado: dois cliques ao mesmo tempo
        #   (ou a cura grátis chegando) não cobram duas vezes pela mesma cura.
        pokemons = list(PokemonCapturado.objects.select_for_update()
                        .filter(pk__in=[p.pk for p in pokemons], jogador=perfil,
                                desmaiado_ate__gt=timezone.now()))
        if not pokemons:
            raise TeamError('Nenhum pokémon para curar.')
        total = sum(heal_cost(p) for p in pokemons)
        try:
            spend_coins(perfil, total)
        except ShopError as error:
            raise TeamError(str(error)) from error
        PokemonCapturado.objects.filter(pk__in=[p.pk for p in pokemons]).update(desmaiado_ate=None)
    healed = {p.pk for p in pokemons}
    for pokemon in asked:   # deixa em dia os objetos de quem chamou
        if pokemon.pk in healed:
            pokemon.desmaiado_ate = None
    return total


# ---------- auto-selecionar a equipe (fase 6) ----------

def stat_total(pokemon):
    """Soma dos 6 status do pokémon no nível atual (mesma conta da página de detalhes)."""
    species = pokemon.especie
    total = calculate_hp(species.hp_base, pokemon.iv_hp, pokemon.nivel)
    for base, iv in (
        (species.ataque_base, pokemon.iv_ataque),
        (species.defesa_base, pokemon.iv_defesa),
        (species.ataque_especial_base, pokemon.iv_ataque_especial),
        (species.defesa_especial_base, pokemon.iv_defesa_especial),
        (species.velocidade_base, pokemon.iv_velocidade),
    ):
        total += calculate_stat(base, iv, pokemon.nivel)
    return total


def auto_select_team(perfil):
    """
    Monta a equipe sozinho: os 6 pokémon NÃO desmaiados com a maior soma de status,
    do mais forte (entra primeiro) para o mais fraco. Quem estava na equipe e ficou de fora
    volta para a coleção. Devolve a nova equipe (lista, na ordem).
    """
    now = timezone.now()
    ready = [p for p in PokemonCapturado.objects.filter(jogador=perfil).select_related('especie')
             if p.desmaiado_ate is None or p.desmaiado_ate <= now]
    if not ready:
        raise TeamError('Nenhum pokémon pronto para batalhar: cure os desmaiados no Centro Pokémon.')
    ready.sort(key=lambda p: (-stat_total(p), -p.nivel, p.pk))
    chosen = ready[:TEAM_SIZE]
    with transaction.atomic():
        PokemonCapturado.objects.filter(jogador=perfil).update(posicao_equipe=None)
        for position, pokemon in enumerate(chosen, start=1):
            PokemonCapturado.objects.filter(pk=pokemon.pk).update(posicao_equipe=position)
            pokemon.posicao_equipe = position
    return chosen
