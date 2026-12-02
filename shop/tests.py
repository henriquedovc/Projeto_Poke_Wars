"""
Testes da economia: moedas, itens, loja, gacha pago e moedas por vitória.

Como rodar:  python manage.py test shop
"""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from pokedex.models import EspeciePokemon

from .economy import (GACHA_COST, STARTING_BALLS, STARTING_COINS, ShopError, battle_coins,
                      buy_item, item_quantity, spend_coins)
from .models import InventoryItem, Item


def especie(nome='rattata', raridade='comum', pokeapi_id=19):
    return EspeciePokemon.objects.create(
        pokeapi_id=pokeapi_id, nome=nome, tipo_primario='normal', raridade=raridade,
        hp_base=30, ataque_base=56, defesa_base=35, ataque_especial_base=25,
        defesa_especial_base=35, velocidade_base=72,
    )


class CatalogTests(TestCase):
    def test_migracao_cria_os_12_itens(self):
        self.assertEqual(Item.objects.filter(kind='pokebola').count(), 6)
        self.assertEqual(Item.objects.filter(kind='pokelure').count(), 6)
        precos = list(Item.objects.filter(kind='pokebola').order_by('price').values_list('price', flat=True))
        self.assertEqual(precos, [20, 50, 120, 300, 800, 3000])
        usos = list(Item.objects.filter(kind='pokelure').order_by('price').values_list('lure_uses', flat=True))
        self.assertEqual(usos, [100, 75, 50, 35, 25, 15])
        mitica = Item.objects.get(kind='pokebola', rarity='mitico')
        self.assertTrue(mitica.guaranteed_catch)
        self.assertEqual(mitica.effect_label, 'Captura garantida')
        self.assertEqual(Item.objects.get(kind='pokebola', rarity='incomum').effect_label,
                         'Chance de captura ×1,5')


class EconomyTests(TestCase):
    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.bola = Item.objects.get(kind='pokebola', rarity='comum')
        self.lure = Item.objects.get(kind='pokelure', rarity='raro')   # 600

    def test_jogador_novo_ganha_kit_inicial(self):
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, STARTING_COINS)
        self.assertEqual(item_quantity(self.perfil, self.bola), STARTING_BALLS)

    def test_comprar_desconta_moedas_e_soma_no_inventario(self):
        buy_item(self.perfil, self.bola, 3)
        self.assertEqual(self.perfil.moedas, STARTING_COINS - 60)
        self.assertEqual(item_quantity(self.perfil, self.bola), STARTING_BALLS + 3)
        self.assertEqual(InventoryItem.objects.filter(player=self.perfil).count(), 1)

    def test_sem_moedas_nao_compra_nada(self):
        with self.assertRaises(ShopError):
            buy_item(self.perfil, self.lure, 1)
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, STARTING_COINS)
        self.assertEqual(item_quantity(self.perfil, self.lure), 0)

    def test_quantidade_invalida(self):
        for quantidade in (0, 100):
            with self.assertRaises(ShopError):
                buy_item(self.perfil, self.bola, quantidade)

    def test_gastar_exatamente_o_saldo(self):
        spend_coins(self.perfil, STARTING_COINS)
        self.assertEqual(self.perfil.moedas, 0)
        with self.assertRaises(ShopError):
            spend_coins(self.perfil, 1)

    def test_moedas_por_vitoria(self):
        self.assertEqual(battle_coins(especie(raridade='comum'), 5), 12)          # (10 + 2,5) × 1
        self.assertEqual(battle_coins(especie('pikachu', 'incomum', 25), 20), 30)  # (10 + 10) × 1,5
        self.assertEqual(battle_coins(especie('mew', 'mitico', 151), 50), 280)     # (10 + 25) × 8


class ShopViewTests(TestCase):
    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.perfil.inicial_escolhido = True   # já passou pela escolha do inicial (fase 2)
        self.perfil.save(update_fields=['inicial_escolhido'])
        self.client.login(username='ash', password='x')
        self.bola = Item.objects.get(kind='pokebola', rarity='incomum')   # 50

    def test_loja_precisa_de_login(self):
        self.client.logout()
        resposta = self.client.get(reverse('shop'))
        self.assertEqual(resposta.status_code, 302)

    def test_pagina_lista_itens_e_saldo(self):
        resposta = self.client.get(reverse('shop'))
        self.assertContains(resposta, 'Pokébola Mítica')
        self.assertContains(resposta, 'Pokelure Comum')
        self.assertContains(resposta, 'Dura 100 encontros')
        self.assertContains(resposta, 'class="nav-coins"')   # moedas no cabeçalho

    def test_comprar_pela_pagina(self):
        resposta = self.client.post(reverse('shop_buy', args=[self.bola.pk]), {'quantidade': '2'}, follow=True)
        self.assertContains(resposta, 'Você comprou 2× Pokébola Incomum!')
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, STARTING_COINS - 100)
        self.assertEqual(item_quantity(self.perfil, self.bola), 2)

    def test_comprar_sem_moedas_mostra_erro(self):
        cara = Item.objects.get(kind='pokebola', rarity='mitico')
        resposta = self.client.post(reverse('shop_buy', args=[cara.pk]), {'quantidade': '1'}, follow=True)
        self.assertContains(resposta, 'Moedas insuficientes')
        self.assertEqual(item_quantity(self.perfil, cara), 0)

    def test_quantidade_texto_vira_erro(self):
        resposta = self.client.post(reverse('shop_buy', args=[self.bola.pk]), {'quantidade': 'abc'}, follow=True)
        self.assertContains(resposta, 'Escolha uma quantidade')

    def test_comprar_so_por_post(self):
        resposta = self.client.get(reverse('shop_buy', args=[self.bola.pk]))
        self.assertEqual(resposta.status_code, 405)


class PaidGachaTests(TestCase):
    def setUp(self):
        cache.clear()
        especie()
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.perfil.inicial_escolhido = True   # já passou pela escolha do inicial (fase 2)
        self.perfil.save(update_fields=['inicial_escolhido'])
        self.client.login(username='ash', password='x')

    def tearDown(self):
        cache.clear()

    def test_captura_custa_moedas(self):
        resposta = self.client.post(reverse('gacha'))
        self.assertIsNotNone(resposta.context['pokemon_capturado'])
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, STARTING_COINS - GACHA_COST)

    def test_sem_moedas_nao_captura_nem_inicia_cooldown(self):
        self.perfil.moedas = GACHA_COST - 1
        self.perfil.save()
        resposta = self.client.post(reverse('gacha'))
        self.assertNotIn('pokemon_capturado', resposta.context)
        self.assertContains(resposta, 'Moedas insuficientes')
        self.assertEqual(self.perfil.pokemons.count(), 0)
        self.assertIsNone(cache.get(f'pokemon-capture-cooldown:{self.perfil.pk}'))

    def test_cooldown_nao_cobra(self):
        self.client.post(reverse('gacha'))
        resposta = self.client.post(reverse('gacha'))   # ainda no cooldown de 8 s
        self.assertContains(resposta, 'Aguarde')
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, STARTING_COINS - GACHA_COST)

    def test_corrida_no_banco_devolve_cooldown(self):
        # Outro clique gastou as moedas entre a checagem e a cobrança
        with patch('pokedex.views.spend_coins', side_effect=ShopError('Moedas insuficientes')):
            resposta = self.client.post(reverse('gacha'))
        self.assertContains(resposta, 'Moedas insuficientes')
        self.assertEqual(self.perfil.pokemons.count(), 0)
        self.assertIsNone(cache.get(f'pokemon-capture-cooldown:{self.perfil.pk}'))

    def test_pagina_mostra_custo_e_saldo(self):
        resposta = self.client.get(reverse('gacha'))
        self.assertContains(resposta, f'CAPTURAR ({GACHA_COST})')
        self.assertContains(resposta, f'{GACHA_COST} moedas')
