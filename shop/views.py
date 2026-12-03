from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.security import parse_int

from .economy import MAX_BUY_QUANTITY, ShopError, buy_item
from .lures import LURE_COOLDOWN_MINUTES, activate_lure, cooldown_left, format_wait, lure_state
from .models import InventoryItem, Item


@login_required
def shop_view(request):
    perfil = request.user.perfiljogador
    owned = dict(InventoryItem.objects.filter(player=perfil).values_list('item_id', 'quantity'))
    sections = []
    for kind, label in Item.KIND_CHOICES:
        items = list(Item.objects.filter(kind=kind).order_by('price'))
        for item in items:
            item.owned = owned.get(item.pk, 0)
            item.affordable = item.price <= perfil.moedas
        sections.append({'kind': kind, 'label': label, 'items': items})
    state = lure_state(perfil)
    wait = cooldown_left(state)
    return render(request, 'shop/shop.html', {
        'sections': sections,
        'coins': perfil.moedas,
        'max_quantity': MAX_BUY_QUANTITY,
        'lure': state if state is not None and state.is_active else None,
        'lure_wait': format_wait(wait) if wait else '',
        'lure_cooldown_minutes': LURE_COOLDOWN_MINUTES,
    })


@login_required
@require_POST
def buy_item_view(request, item_id):
    perfil = request.user.perfiljogador
    item = get_object_or_404(Item, pk=item_id)
    # ⚠ Número inválido vira 0 e o buy_item recusa (a regra de 1 a MAX_BUY_QUANTITY fica lá)
    quantity = parse_int(request.POST.get('quantidade', '1'), default=0)
    try:
        buy_item(perfil, item, quantity)
    except ShopError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'Você comprou {quantity}× {item.name}!')
    return redirect('shop')


@login_required
@require_POST
def activate_lure_view(request, item_id):
    """Ativa (ou troca para) uma pokelure da mochila."""
    perfil = request.user.perfiljogador
    item = get_object_or_404(Item, pk=item_id, kind=Item.KIND_POKELURE)
    try:
        _, old, refunded = activate_lure(perfil, item)
    except ShopError as error:
        messages.error(request, str(error))
    else:
        text = f'{item.name} ativada! Dura {item.lure_uses} encontros selvagens.'
        if old is not None:
            text += (f' A {old.name} voltou para a mochila (não tinha sido usada).' if refunded
                     else f' A {old.name} que estava ativa foi descartada.')
        messages.success(request, text)
    return redirect(f"{reverse('shop')}#shop-pokelure")
