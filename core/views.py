from django.shortcuts import render

from battles.models import Battle
from pokedex.models import EspeciePokemon, Move


def home(request):
    """Tela de início: apresenta o jogo e leva o jogador para o próximo passo."""
    # O template usa especie.sprite (GIF se houver, senão este PNG): filtrar pelo PNG basta.
    sprites = list(
        EspeciePokemon.objects.exclude(sprite_url__isnull=True).exclude(sprite_url='')
        .order_by('?')[:3]
    )
    active_battle = None
    team_size = 0
    needs_starter = False
    if request.user.is_authenticated:
        perfil = request.user.perfiljogador
        active_battle = Battle.objects.filter(status='active', participants__player=perfil).first()
        team_size = perfil.pokemons.count()
        needs_starter = not perfil.inicial_escolhido

    return render(request, 'home.html', {
        'species_count': EspeciePokemon.objects.count(),
        'move_count': Move.objects.count(),
        'step_sprites': sprites,
        'active_battle': active_battle,
        'team_size': team_size,
        'needs_starter': needs_starter,
    })
