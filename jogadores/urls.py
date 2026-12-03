from django.contrib.auth import views as auth_views
from django.urls import path

from core.security import rate_limit

from . import views

# ⚠ Limites contra robôs (core/security.py): por IP, contando só os envios do formulário (POST).
#   Entrar: 10 tentativas a cada 5 min (adivinhar senha fica inviável).
LOGIN_LIMIT, LOGIN_WINDOW = 10, 5 * 60

urlpatterns = [
    path('registrar/', views.register_view, name='register'),
    path('entrar/', rate_limit('login', LOGIN_LIMIT, LOGIN_WINDOW, by='ip')(
        auth_views.LoginView.as_view(template_name='jogadores/login.html',
                                     redirect_authenticated_user=True)), name='login'),
    path('sair/', auth_views.LogoutView.as_view(next_page='login'), name='logout'),
]
