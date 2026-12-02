from django.contrib import admin
from .models import EspeciePokemon, PokemonCapturado, Move, EspecieMovimento, Evolucao

admin.site.register(EspeciePokemon)
admin.site.register(PokemonCapturado)
admin.site.register(Move)
admin.site.register(EspecieMovimento)


@admin.register(Evolucao)
class EvolucaoAdmin(admin.ModelAdmin):
    list_display = ('especie_origem', 'especie_destino', 'gatilho', 'nivel_minimo', 'item')
    list_filter = ('gatilho',)
    search_fields = ('especie_origem__nome', 'especie_destino__nome')
