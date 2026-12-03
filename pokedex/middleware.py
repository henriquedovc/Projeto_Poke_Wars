"""
Pokémon inicial obrigatório: enquanto o jogador logado não escolheu o inicial,
as páginas de jogo (captura, time, batalha, loja) levam para a tela de escolha.

Continuam abertas: início, Pokédex, login/logout/cadastro, admin e a própria escolha.
"""
from django.shortcuts import redirect

# Módulos das views "de jogo"
# ⚠ App novo com páginas de jogo? Adicione o módulo de views dele aqui, senão quem ainda não
#   escolheu o inicial consegue abrir essas páginas.
GAMEPLAY_VIEW_MODULES = ('pokedex.views', 'battles.views', 'battles.pvp_views', 'shop.views')
# Views desses módulos que não precisam do inicial
OPEN_VIEWS = {'pokedex_list', 'choose_starter_view'}


class StarterRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, 'user', None)
        if user is None or not user.is_authenticated:
            return None
        if view_func.__module__ not in GAMEPLAY_VIEW_MODULES or view_func.__name__ in OPEN_VIEWS:
            return None
        perfil = getattr(user, 'perfiljogador', None)
        if perfil is not None and not perfil.inicial_escolhido:
            return redirect('choose_starter')
        return None
