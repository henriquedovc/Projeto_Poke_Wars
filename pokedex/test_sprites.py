"""
Testes dos GIFs animados (EspeciePokemon.sprite / sprite_costas) e do fallback para o PNG.

Como rodar:  python manage.py test pokedex
"""
from types import SimpleNamespace

from django.test import SimpleTestCase

from battles.views import _participant_card
from .models import EspeciePokemon

PNG = 'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/25.png'
GIF = 'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/showdown/25.gif'
GIF_COSTAS = 'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/showdown/back/25.gif'


def especie(**campos):
    # Sem salvar no banco: as properties só leem os campos.
    return EspeciePokemon(pokeapi_id=25, nome='pikachu', sprite_url=PNG, **campos)


class SpriteFallbackTests(SimpleTestCase):
    def test_sem_gif_usa_png(self):
        self.assertEqual(especie().sprite, PNG)
        self.assertEqual(especie().sprite_costas, PNG)

    def test_gif_de_frente_tem_prioridade(self):
        self.assertEqual(especie(gif_frente_url=GIF).sprite, GIF)

    def test_costas_cai_no_gif_de_frente_quando_nao_ha_gif_de_costas(self):
        self.assertEqual(especie(gif_frente_url=GIF).sprite_costas, GIF)
        self.assertEqual(especie(gif_frente_url=GIF, gif_costas_url=GIF_COSTAS).sprite_costas, GIF_COSTAS)

    def test_sem_nenhuma_imagem_devolve_texto_vazio(self):
        self.assertEqual(EspeciePokemon(nome='x').sprite, '')
        self.assertEqual(EspeciePokemon(nome='x').sprite_costas, '')


class SwitchCardTests(SimpleTestCase):
    """A troca animada (battle-fx.js) usa costas só para o lado de quem está vendo."""

    def card(self, side, my_side):
        participant = SimpleNamespace(
            species=especie(gif_frente_url=GIF, gif_costas_url=GIF_COSTAS), side=side, level=5,
        )
        # _name e to_combatant precisam de um participante de verdade: só o sprite importa aqui.
        from battles import views
        original_name, original_combatant = views._name, views.to_combatant
        views._name = lambda p: 'pikachu'
        views.to_combatant = lambda p: SimpleNamespace(max_hp=20)
        try:
            return _participant_card(participant, my_side)
        finally:
            views._name, views.to_combatant = original_name, original_combatant

    def test_meu_lado_usa_gif_de_costas(self):
        self.assertEqual(self.card(side=2, my_side=2)['sprite'], GIF_COSTAS)

    def test_lado_do_oponente_usa_gif_de_frente(self):
        self.assertEqual(self.card(side=1, my_side=2)['sprite'], GIF)
