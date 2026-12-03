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
