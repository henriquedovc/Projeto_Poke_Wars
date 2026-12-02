"""
Deixa a pokelure ativa disponível em todos os templates (para o cabeçalho mostrar os usos).
"""
from .lures import active_lure as _active_lure


def active_lure(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or not hasattr(user, 'perfiljogador'):
        return {}
    return {'active_lure': _active_lure(user.perfiljogador)}
