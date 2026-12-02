"""
Regras de moedas e itens (camada entre as views e os models).

Valores aprovados (ver PROJECT_CONTEXT_POKE_WARS.md, seção 7.1):
    - vitória contra selvagem: (10 + nível do selvagem / 2) × multiplicador da raridade da espécie
    - derrota ou fuga: 0 moedas
    - gacha instantâneo: 100 moedas (+ o cooldown de 8 s que já existia)
    - jogador novo: 200 moedas + 10 pokébolas comuns

Toda mudança de moedas é feita com UPDATE no banco (F('moedas') ...), assim dois
cliques ao mesmo tempo não conseguem gastar a mesma moeda duas vezes.
"""
from django.db import transaction
from django.db.models import F

from jogadores.models import PerfilJogador

from .models import InventoryItem, Item

# ⚠ Valores aprovados no PROJECT_CONTEXT_POKE_WARS.md (seção 7.1): se mudar aqui, atualize o .md.
# ⚠ O kit inicial também está escrito na migração shop/0002 (KIT_MOEDAS/KIT_POKEBOLAS), que deu o kit
#   a quem já tinha conta. Mudar aqui só vale para jogadores NOVOS.
# ⚠ Preço, bônus de captura e usos da pokelure NÃO ficam aqui: estão no banco (model Item, criados
#   pela migração shop/0002). Para mudar, use o admin ou crie uma migração de dados nova.
STARTING_COINS = 200
STARTING_BALLS = 10          # pokébolas comuns
GACHA_COST = 100
MAX_BUY_QUANTITY = 99        # por compra

WIN_COIN_MULTIPLIER = {
    'comum': 1,
    'incomum': 1.5,
    'raro': 2,
    'epico': 3,
    'lendario': 5,
    'mitico': 8,
}


class ShopError(Exception):
    """Erro de regra da loja (ex.: moedas insuficientes). A view mostra a mensagem."""


# ---------- moedas ----------

def battle_coins(species, level):
    """Moedas por vencer um selvagem dessa espécie e nível (arredonda para baixo)."""
    multiplier = WIN_COIN_MULTIPLIER.get(species.raridade, 1)
    return int((10 + level / 2) * multiplier)


def add_coins(perfil, amount):
    if amount <= 0:
        return
    PerfilJogador.objects.filter(pk=perfil.pk).update(moedas=F('moedas') + amount)
    perfil.refresh_from_db(fields=['moedas'])


def spend_coins(perfil, amount):
    """Tira moedas do jogador. Levanta ShopError se ele não tiver o suficiente."""
    updated = (PerfilJogador.objects
               .filter(pk=perfil.pk, moedas__gte=amount)
               .update(moedas=F('moedas') - amount))
    perfil.refresh_from_db(fields=['moedas'])
    if not updated:
        raise ShopError(f'Moedas insuficientes: precisa de {amount}, você tem {perfil.moedas}.')


# ---------- itens ----------

def give_item(perfil, item, quantity=1):
    entry, _ = InventoryItem.objects.get_or_create(player=perfil, item=item)
    InventoryItem.objects.filter(pk=entry.pk).update(quantity=F('quantity') + quantity)


def item_quantity(perfil, item):
    entry = InventoryItem.objects.filter(player=perfil, item=item).first()
    return entry.quantity if entry else 0


def buy_item(perfil, item, quantity=1):
    """Compra `quantity` unidades do item. Tudo ou nada (se faltar moeda, nada muda)."""
    if not 1 <= quantity <= MAX_BUY_QUANTITY:
        raise ShopError(f'Escolha uma quantidade de 1 a {MAX_BUY_QUANTITY}.')
    with transaction.atomic():
        spend_coins(perfil, item.price * quantity)
        give_item(perfil, item, quantity)


def grant_starting_kit(perfil):
    """Kit do jogador novo: moedas iniciais + pokébolas comuns."""
    add_coins(perfil, STARTING_COINS)
    ball = Item.objects.filter(kind=Item.KIND_POKEBALL, rarity='comum').first()
    if ball is not None:
        give_item(perfil, ball, STARTING_BALLS)
