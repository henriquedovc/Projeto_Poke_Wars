"""
Testes das pokelures (fase 5): ativar, trocar, gastar usos, perder com a equipe desmaiada
(cooldown), sorteio ponderado de espécie/IV e o que aparece nas telas.

Como rodar:  python manage.py test shop
"""
import random
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from battles.models import Battle
from battles import test_team_battle
from pokedex.models import EspeciePokemon

from .economy import ShopError, give_item, item_quantity
from .lures import (IV_ROLLS, LURE_COOLDOWN_MINUTES, RARITY_ORDER, activate_lure, active_lure,
                    lose_lure, lure_state, roll_ivs, roll_species, roll_wild_encounter,
                    species_weights, use_lure)
from .models import Item


def lure(rarity):
    return Item.objects.get(kind=Item.KIND_POKELURE, rarity=rarity)


class LureRulesTests(TestCase):
    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.comum = lure('comum')     # 100 usos
        self.mitica = lure('mitico')   # 15 usos
        give_item(self.perfil, self.comum, 2)
        give_item(self.perfil, self.mitica, 1)

    def test_ativar_gasta_uma_do_inventario(self):
        state, old, refunded = activate_lure(self.perfil, self.comum)
        self.assertEqual(state.item, self.comum)
        self.assertEqual(state.uses_left, 100)
        self.assertIsNone(old)
        self.assertFalse(refunded)
        self.assertEqual(item_quantity(self.perfil, self.comum), 1)
        self.assertEqual(active_lure(self.perfil).item, self.comum)

    def test_sem_pokelure_na_mochila_nao_ativa(self):
        with self.assertRaises(ShopError):
            activate_lure(self.perfil, lure('raro'))
        self.assertIsNone(active_lure(self.perfil))

    def test_pokebola_nao_e_pokelure(self):
        with self.assertRaises(ShopError):
            activate_lure(self.perfil, Item.objects.get(kind=Item.KIND_POKEBALL, rarity='comum'))

    def test_trocar_antes_de_usar_devolve_a_antiga(self):
        activate_lure(self.perfil, self.comum)
        state, old, refunded = activate_lure(self.perfil, self.mitica)
        self.assertEqual(old, self.comum)
        self.assertTrue(refunded)
        self.assertEqual(state.uses_left, 15)
        self.assertEqual(item_quantity(self.perfil, self.comum), 2)   # voltou para a mochila
        self.assertEqual(item_quantity(self.perfil, self.mitica), 0)

    def test_trocar_depois_de_usar_descarta_a_antiga(self):
        activate_lure(self.perfil, self.comum)
        use_lure(self.perfil)
        _, old, refunded = activate_lure(self.perfil, self.mitica)
        self.assertEqual(old, self.comum)
        self.assertFalse(refunded)
        self.assertEqual(item_quantity(self.perfil, self.comum), 1)

    def test_cada_encontro_gasta_um_uso_e_ela_acaba(self):
        activate_lure(self.perfil, self.mitica)
        for restantes in range(14, -1, -1):
            self.assertEqual(use_lure(self.perfil), self.mitica)
            self.assertEqual(lure_state(self.perfil).uses_left, restantes)
        self.assertIsNone(active_lure(self.perfil))
        self.assertIsNone(use_lure(self.perfil))   # sem pokelure: nada a gastar

    def test_perder_com_pokelure_ativa_tira_ela_e_comeca_o_cooldown(self):
        activate_lure(self.perfil, self.comum)
        agora = timezone.now()
        self.assertEqual(lose_lure(self.perfil, now=agora), self.comum)
        state = lure_state(self.perfil)
        self.assertIsNone(state.item)
        self.assertEqual(state.cooldown_until, agora + timedelta(minutes=LURE_COOLDOWN_MINUTES))

        with self.assertRaises(ShopError):   # 9 minutos depois ainda não pode
            activate_lure(self.perfil, self.mitica, now=agora + timedelta(minutes=9))
        self.assertEqual(item_quantity(self.perfil, self.mitica), 1)   # não gastou

        state, _, _ = activate_lure(self.perfil, self.mitica, now=agora + timedelta(minutes=10, seconds=1))
        self.assertEqual(state.item, self.mitica)
        self.assertIsNone(state.cooldown_until)

    def test_perder_sem_pokelure_nao_tem_cooldown(self):
        self.assertIsNone(lose_lure(self.perfil))
        activate_lure(self.perfil, self.comum)   # não levanta erro


class LureRollTests(TestCase):
    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        # uma espécie de cada raridade
        for numero, raridade in enumerate(RARITY_ORDER, start=1):
            EspeciePokemon.objects.create(
                pokeapi_id=numero, nome=f'especie-{raridade}', tipo_primario='normal',
                raridade=raridade, hp_base=50, ataque_base=50, defesa_base=50,
                ataque_especial_base=50, defesa_especial_base=50, velocidade_base=50,
            )

    def test_pesos_sem_pokelure_sao_a_quantidade_de_especies(self):
        counts = {'comum': 400, 'raro': 200, 'mitico': 20}
        self.assertEqual(species_weights(counts), [400, 0, 200, 0, 0, 20])

    def test_pokelure_mais_rara_puxa_raridades_altas(self):
        counts = {rarity: 100 for rarity in RARITY_ORDER}
        sem = species_weights(counts)
        comum = species_weights(counts, 'comum')
        mitica = species_weights(counts, 'mitico')
        self.assertEqual(sem, [100] * 6)
        self.assertEqual(comum[0], 100)   # a raridade comum não muda
        self.assertAlmostEqual(mitica[5], 100 * 2 ** 5)
        self.assertGreater(mitica[5], comum[5])
        # a chance de mítico cresce com a raridade da pokelure
        chances = [species_weights(counts, r)[5] / sum(species_weights(counts, r)) for r in RARITY_ORDER]
        self.assertEqual(chances, sorted(chances))

    def test_sorteio_de_especie_com_pokelure_mitica_acha_mais_raros(self):
        def raros(lure_rarity):
            rng = random.Random(42)
            altas = ('lendario', 'mitico')
            return sum(roll_species(lure_rarity, rng).raridade in altas for _ in range(300))
        self.assertGreater(raros('mitico'), raros(None) * 2)

    def test_ivs_melhor_de_n_conjuntos(self):
        def media(lure_rarity):
            rng = random.Random(7)
            return sum(sum(roll_ivs(lure_rarity, rng).values()) for _ in range(300)) / 300
        self.assertEqual(IV_ROLLS['mitico'], 12)
        sem, comum, mitica = media(None), media('comum'), media('mitico')
        self.assertLess(sem, comum)
        self.assertLess(comum, mitica)
        ivs = roll_ivs('mitico', random.Random(1))
        self.assertEqual(len(ivs), 6)
        self.assertTrue(all(0 <= v <= 31 for v in ivs.values()))

    def test_encontro_gasta_uso_e_devolve_a_pokelure(self):
        give_item(self.perfil, lure('raro'), 1)
        activate_lure(self.perfil, lure('raro'))
        especie, ivs, usada = roll_wild_encounter(self.perfil)
        self.assertIsNotNone(especie)
        self.assertEqual(len(ivs), 6)
        self.assertEqual(usada, lure('raro'))
        self.assertEqual(lure_state(self.perfil).uses_left, 49)

    def test_encontro_sem_pokelure(self):
        _, _, usada = roll_wild_encounter(self.perfil)
        self.assertIsNone(usada)


class LureBattleTests(TestCase):
    """A pokelure dentro da batalha selvagem (usa o cenário dos testes de equipe)."""
    setUp = test_team_battle.TeamBattleTests.setUp
    _pokemon = test_team_battle.TeamBattleTests._pokemon
    _start = test_team_battle.TeamBattleTests._start
    _turn = test_team_battle.TeamBattleTests._turn

    def test_equipe_desmaiada_perde_a_pokelure(self):
        give_item(self.perfil, lure('epico'), 1)
        activate_lure(self.perfil, lure('epico'))
        battle = self._start()
        self._turn(battle, self.tackle)
        acoes = self._turn(battle, self.tackle)   # Rato2 desmaia: perdeu
        self.assertEqual(battle.winner_side, 2)
        self.assertEqual(acoes[-1].kind, 'info')
        self.assertIn('Pokelure', acoes[-1].messages[0])
        self.assertIsNone(active_lure(self.perfil))
        self.assertIsNotNone(lure_state(self.perfil).cooldown_until)

    def test_derrota_sem_pokelure_nao_cria_cooldown(self):
        battle = self._start()
        self._turn(battle, self.tackle)
        acoes = self._turn(battle, self.tackle)
        self.assertNotEqual(acoes[-1].kind, 'info')
        self.assertIsNone(lure_state(self.perfil))

    def test_fugir_nao_perde_a_pokelure(self):
        from battles.services import flee
        give_item(self.perfil, lure('comum'), 1)
        activate_lure(self.perfil, lure('comum'))
        battle = self._start()
        flee(battle, self.perfil)
        self.assertIsNotNone(active_lure(self.perfil))


class LureViewTests(TestCase):
    setUp_team = test_team_battle.TeamBattleTests.setUp
    _pokemon = test_team_battle.TeamBattleTests._pokemon

    def setUp(self):
        self.setUp_team()
        self.client.login(username='ash', password='x')
        self.raro = lure('raro')
        give_item(self.perfil, self.raro, 1)

    def test_ativar_pela_loja_e_ver_no_cabecalho(self):
        resposta = self.client.post(reverse('activate_lure', args=[self.raro.pk]))
        self.assertRedirects(resposta, reverse('shop') + '#shop-pokelure', fetch_redirect_response=False)
        pagina = self.client.get(reverse('shop'))
        self.assertContains(pagina, 'POKELURE ATIVA')
        self.assertContains(pagina, '50</strong> de 50 encontros restantes', html=False)
        self.assertContains(pagina, 'nav-lure--raro')
        self.assertContains(self.client.get(reverse('team')), 'ativa: mais 50 encontros')

    def test_batalhar_gasta_um_uso_e_marca_a_batalha(self):
        activate_lure(self.perfil, self.raro)
        self.client.post(reverse('start_wild_battle'))
        battle = Battle.objects.get()
        self.assertEqual(battle.lure, self.raro)
        self.assertEqual(lure_state(self.perfil).uses_left, 49)
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'ATRAÍDO POR')

    def test_cooldown_aparece_na_loja_e_bloqueia(self):
        activate_lure(self.perfil, self.raro)
        lose_lure(self.perfil)
        give_item(self.perfil, self.raro, 1)
        pagina = self.client.get(reverse('shop'))
        self.assertContains(pagina, 'POKELURE EM ESPERA')
        self.client.post(reverse('activate_lure', args=[self.raro.pk]))
        self.assertIsNone(active_lure(self.perfil))
        self.assertEqual(item_quantity(self.perfil, self.raro), 1)
