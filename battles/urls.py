from django.urls import path

from . import views

urlpatterns = [
    path('batalha/', views.battle_home, name='battle_home'),
    path('batalha/selvagem/<int:captura_id>/', views.start_wild_battle_view, name='start_wild_battle'),
    path('batalha/<int:battle_id>/', views.battle_detail, name='battle_detail'),
    path('batalha/<int:battle_id>/golpe/', views.choose_move_view, name='battle_choose_move'),
    path('batalha/<int:battle_id>/fugir/', views.flee_view, name='battle_flee'),
    path('batalha/<int:battle_id>/pokebola/', views.throw_ball_view, name='battle_throw_ball'),
]
