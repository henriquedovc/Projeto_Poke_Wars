from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .economy import MAX_BUY_QUANTITY, ShopError, buy_item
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
    return render(request, 'shop/shop.html', {
        'sections': sections,
        'coins': perfil.moedas,
        'max_quantity': MAX_BUY_QUANTITY,
    })


@login_required
@require_POST
def buy_item_view(request, item_id):
    perfil = request.user.perfiljogador
    item = get_object_or_404(Item, pk=item_id)
    quantity = request.POST.get('quantidade', '1').strip()
    quantity = int(quantity) if quantity.isdigit() else 0
    try:
        buy_item(perfil, item, quantity)
    except ShopError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'Você comprou {quantity}× {item.name}!')
    return redirect('shop')
