"""
Rotas do site. Cada app tem as suas (pokedex/urls.py, jogadores/urls.py, battles/urls.py, shop/urls.py).
O endereço do admin vem do .env (ADMIN_URL, ver core/settings.py).
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from . import views

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path('', views.home, name='home'),
    path('', include('pokedex.urls')),
    path('', include('jogadores.urls')),
    path('', include('battles.urls')),
    path('', include('shop.urls')),
]
