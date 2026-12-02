from django.urls import path

from . import views

urlpatterns = [
    path('pokedex/', views.pokedex_list, name='pokedex_list'),
    path('inicial/', views.choose_starter_view, name='choose_starter'),
    path('capturar/', views.gacha_view, name='gacha'),
    path('meus-pokemons/', views.my_pokemons, name='my_pokemons'),
    path('meus-pokemons/deletar/', views.delete_filtered_captures, name='delete_filtered_captures'),
    path('meus-pokemons/<int:captura_id>/', views.pokemon_detail, name='pokemon_detail'),
    path('meus-pokemons/<int:captura_id>/evoluir/', views.evolve_pokemon, name='evolve_pokemon'),
    path('equipe/', views.team_view, name='team'),
    path('equipe/auto-selecionar/', views.team_auto_select, name='team_auto_select'),
    path('equipe/<int:captura_id>/<str:acao>/', views.team_change, name='team_change'),
    path('centro-pokemon/', views.pokemon_center, name='pokemon_center'),
    path('centro-pokemon/curar/', views.heal_view, name='pokemon_center_heal'),
]
