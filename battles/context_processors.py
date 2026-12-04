"""
Número de desafios PvP recebidos e pendentes, para o selo no link "PvP" do cabeçalho (base.html).
⚠ Registrado em core/settings.py (TEMPLATES -> context_processors).
"""
from datetime import timedelta

from django.utils import timezone


def pvp_invites(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or not hasattr(user, 'perfiljogador'):
        return {}
    from .models import PvpChallenge
    from .pvp import CHALLENGE_MINUTES
    limit = timezone.now() - timedelta(minutes=CHALLENGE_MINUTES)
    count = PvpChallenge.objects.filter(opponent=user.perfiljogador, status='pending',
                                        created_at__gte=limit).count()
    return {'pvp_invites': count}


def active_battle(request):
    """
    Id da batalha em andamento do jogador (selvagem ou PvP), ou None.
    Usado no menu "Jogar" do cabeçalho (item "Continuar batalha") e no painel de batalha da
    página Equipe e batalha (pokedex/team.html).
    ⚠ Registrado em core/settings.py (TEMPLATES -> context_processors). Roda em toda página:
      é uma consulta só (status + participante), mantenha leve.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or not hasattr(user, 'perfiljogador'):
        return {}
    from .models import Battle
    battle_id = (Battle.objects.filter(status='active', participants__player=user.perfiljogador)
                 .values_list('pk', flat=True).first())
    return {'active_battle_id': battle_id}
