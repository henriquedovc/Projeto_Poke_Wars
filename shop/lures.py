"""
Pokelures (fase 5): funcionam como incenso nos encontros selvagens.

Regras (ver PROJECT_CONTEXT_POKE_WARS.md, seção 7.1):
    - Ativar gasta 1 pokelure do inventário. Só 1 ativa por vez.
    - Dá para trocar a qualquer hora: a nova entra no lugar da antiga. A antiga se perde,
      a não ser que ainda não tenha sido usada nenhuma vez (aí ela volta para a mochila).
    - Cada encontro selvagem (cada clique em BATALHAR) gasta 1 uso. Usos por raridade:
      comum 100, incomum 75, raro 50, épico 35, lendário 25, mítico 15 (campo Item.lure_uses).
    - Se a equipe inteira desmaiar com pokelure ativa, ela se perde e o jogador espera
      LURE_COOLDOWN_MINUTES (10 min) para ativar outra.

Como a pokelure muda o sorteio do selvagem:
    - Espécie: primeiro sorteia a raridade da espécie e depois uma espécie dessa raridade.
      Sem pokelure, o peso de cada raridade é só quantas espécies existem nela (igual a sortear
      qualquer espécie com a mesma chance, como antes). Com pokelure, o peso da raridade número i
      (comum = 0 ... mítico = 5) é multiplicado por SPECIES_BOOST[pokelure] ** i: quanto mais rara
      a pokelure, mais as raridades altas ganham peso.
    - IVs: a pokelure sorteia IV_ROLLS[pokelure] conjuntos de IVs e fica com o de maior soma.
      Sem pokelure é 1 conjunto só (igual a antes).
"""
import random
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, F
from django.utils import timezone

from pokedex.gacha import IV_MAXIMO, IV_MINIMO
from pokedex.models import EspeciePokemon

from .economy import ShopError, give_item
from .models import InventoryItem, Item, PlayerLure

# ⚠ Valores aprovados no PROJECT_CONTEXT_POKE_WARS.md (7.1 e changelog da fase 5): se mudar, atualize o .md.
# ⚠ Os usos de cada pokelure ficam no banco (Item.lure_uses, migração shop/0002), não aqui.
LURE_COOLDOWN_MINUTES = 10

# ⚠ A posição na lista (comum = 0 ... mítico = 5) é o expoente do SPECIES_BOOST: depende da
#   ordem de EspeciePokemon.RARIDADE_CHOICES.
RARITY_ORDER = [key for key, _ in EspeciePokemon.RARIDADE_CHOICES]   # comum ... mitico

SPECIES_BOOST = {
    'comum': 1.1,
    'incomum': 1.2,
    'raro': 1.35,
    'epico': 1.5,
    'lendario': 1.75,
    'mitico': 2.0,
}

IV_ROLLS = {
    'comum': 2,
    'incomum': 3,
    'raro': 4,
    'epico': 6,
    'lendario': 8,
    'mitico': 12,
}

# ⚠ Nomes dos campos de IV do PokemonCapturado. Esta lista se repete em battles/services.py e
#   pokedex/starter.py: se renomear um campo, mude nos três.
IV_KEYS = ('iv_hp', 'iv_ataque', 'iv_defesa',
           'iv_ataque_especial', 'iv_defesa_especial', 'iv_velocidade')


# ---------- consultar ----------

def lure_state(perfil):
    """A linha PlayerLure do jogador (ou None se ele nunca ativou uma)."""
    return PlayerLure.objects.filter(player=perfil).select_related('item').first()


def active_lure(perfil):
    """A PlayerLure se houver pokelure ativa agora; senão None."""
    state = lure_state(perfil)
    return state if state is not None and state.is_active else None


def cooldown_left(state, now=None):
    """Quanto falta para poder ativar outra pokelure (timedelta) ou None se já pode."""
    if state is None or state.cooldown_until is None:
        return None
    left = state.cooldown_until - (now or timezone.now())
    return left if left.total_seconds() > 0 else None


def format_wait(delta):
    """'4 min 05 s' (o LANGUAGE_CODE do projeto é inglês, então formata na mão)."""
    seconds = max(0, int(delta.total_seconds()))
    return f'{seconds // 60} min {seconds % 60:02d} s'


# ---------- ativar / gastar / perder ----------

def activate_lure(perfil, item, now=None):
    """
    Ativa uma pokelure do inventário (gasta 1). Se já havia outra ativa, ela é trocada:
    volta para a mochila só se ainda não tinha sido usada. Devolve (state, antiga, devolvida).
    Levanta ShopError se não for pokelure, se não tiver no inventário ou se estiver no cooldown.
    """
    if item.kind != Item.KIND_POKELURE:
        raise ShopError('Isso não é uma pokelure.')
    now = now or timezone.now()
    with transaction.atomic():
        state, _ = PlayerLure.objects.select_for_update().get_or_create(player=perfil)
        wait = cooldown_left(state, now)
        if wait is not None:
            raise ShopError(f'Sua equipe desmaiou com uma pokelure ativa. '
                            f'Espere {format_wait(wait)} para ativar outra.')
        used = (InventoryItem.objects
                .filter(player=perfil, item=item, quantity__gte=1)
                .update(quantity=F('quantity') - 1))
        if not used:
            raise ShopError(f'Você não tem {item.name}.')

        old = state.item if state.is_active else None
        refunded = old is not None and state.uses_left >= (old.lure_uses or 0)
        if refunded:
            give_item(perfil, old, 1)

        state.item = item
        state.uses_left = item.lure_uses or 0
        state.cooldown_until = None
        state.save()
    return state, old, refunded


def use_lure(perfil):
    """
    Gasta 1 uso da pokelure ativa (chamado a cada encontro selvagem).
    Devolve o Item da pokelure usada neste encontro, ou None se não havia nenhuma.
    Quando o último uso acaba, a pokelure some.
    """
    with transaction.atomic():
        state = PlayerLure.objects.select_for_update().filter(player=perfil).first()
        if state is None or not state.is_active:
            return None
        item = state.item
        state.uses_left -= 1
        if state.uses_left == 0:
            state.item = None
        state.save(update_fields=['item', 'uses_left'])
    return item


def lose_lure(perfil, now=None):
    """
    A equipe inteira desmaiou: a pokelure ativa se perde e começa o cooldown.
    Devolve o Item perdido, ou None se não havia pokelure ativa (aí não há cooldown).
    """
    now = now or timezone.now()
    with transaction.atomic():
        state = PlayerLure.objects.select_for_update().filter(player=perfil).first()
        if state is None or not state.is_active:
            return None
        lost = state.item
        state.item = None
        state.uses_left = 0
        state.cooldown_until = now + timedelta(minutes=LURE_COOLDOWN_MINUTES)
        state.save(update_fields=['item', 'uses_left', 'cooldown_until'])
    return lost


# ---------- sorteio do selvagem ----------

def species_weights(counts, lure_rarity=None):
    """
    Peso de cada raridade de espécie no sorteio. counts = {raridade: nº de espécies}.
    Devolve uma lista na ordem de RARITY_ORDER.
    """
    boost = SPECIES_BOOST.get(lure_rarity, 1.0)
    return [counts.get(rarity, 0) * boost ** index for index, rarity in enumerate(RARITY_ORDER)]


def roll_species(lure_rarity=None, rng=random):
    """Sorteia a espécie do selvagem (com o peso extra da pokelure, se houver)."""
    counts = dict(EspeciePokemon.objects.values_list('raridade').annotate(total=Count('id')))
    weights = species_weights(counts, lure_rarity)
    if not any(weights):
        return None   # Pokédex vazia
    rarity = rng.choices(RARITY_ORDER, weights=weights)[0]
    species = list(EspeciePokemon.objects.filter(raridade=rarity).values_list('pk', flat=True))
    return EspeciePokemon.objects.get(pk=rng.choice(species))


def roll_ivs(lure_rarity=None, rng=random):
    """Sorteia N conjuntos de IVs (N depende da pokelure) e fica com o de maior soma."""
    best = None
    for _ in range(IV_ROLLS.get(lure_rarity, 1)):
        ivs = {key: rng.randint(IV_MINIMO, IV_MAXIMO) for key in IV_KEYS}
        if best is None or sum(ivs.values()) > sum(best.values()):
            best = ivs
    return best


def roll_wild_encounter(perfil, rng=random):
    """
    Um encontro selvagem: gasta 1 uso da pokelure (se houver) e sorteia espécie e IVs.
    Devolve (espécie, ivs, pokelure usada ou None).
    """
    lure = use_lure(perfil)
    rarity = lure.rarity if lure else None
    return roll_species(rarity, rng), roll_ivs(rarity, rng), lure
