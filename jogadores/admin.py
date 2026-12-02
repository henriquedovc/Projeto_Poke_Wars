from django.contrib import admin

from .models import PerfilJogador


@admin.register(PerfilJogador)
class PerfilJogadorAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'moedas', 'inicial_escolhido', 'data_criacao')
    search_fields = ('usuario__username',)
