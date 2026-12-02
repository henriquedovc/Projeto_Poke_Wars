from django.contrib import admin

from .models import InventoryItem, Item, PlayerLure


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ('name', 'kind', 'rarity', 'price', 'catch_bonus', 'guaranteed_catch', 'lure_uses')
    list_filter = ('kind', 'rarity')
    list_editable = ('price',)


@admin.register(InventoryItem)
class InventoryItemAdmin(admin.ModelAdmin):
    list_display = ('player', 'item', 'quantity')
    list_filter = ('item',)
    search_fields = ('player__usuario__username',)


@admin.register(PlayerLure)
class PlayerLureAdmin(admin.ModelAdmin):
    list_display = ('player', 'item', 'uses_left', 'cooldown_until')
    search_fields = ('player__usuario__username',)
