"""
Testes da auto-batalha (fase 6): regras de parada e de captura, a batalha jogada no
automático e a rodada com vários encontros.

Como rodar:  python manage.py test battles
"""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from pokedex.models import EspecieMovimento, EspeciePokemon, Move, PokemonCapturado
from pokedex.team import add_to_team, faint
from shop.economy import give_item, item_quantity
from shop.lures import activate_lure, active_lure
from shop.models import InventoryItem, Item

from . import auto
from .battle import STRUGGLE
from .models import AutoBattleRun, Battle
from .services import BattleError, start_wild_battle
from .tests import IV_KEYS_TESTE, FakeRng

BAIXOS = {key: 0 for key in IV_KEYS_TESTE}      # IV comum
ALTOS = {key: 31 for key in IV_KEYS_TESTE}      # IV mítico


class AutoTestBase(TestCase):
    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.perfil.inicial_escolhido = True
        self.perfil.save(update_fields=['inicial_escolhido'])
        InventoryItem.objects.filter(player=self.perfil).delete()   # sem o kit inicial: cada teste dá as suas

        self.rattata = EspeciePokemon.objects.create(
            pokeapi_id=19, nome='rattata', tipo_primario='normal', hp_base=30, ataque_base=56,
            defesa_base=35, ataque_especial_base=25, defesa_especial_base=35, velocidade_base=72,
            capture_rate=255, raridade='comum',
        )
        self.mewtwo = EspeciePokemon.objects.create(
            pokeapi_id=150, nome='mewtwo', tipo_primario='psychic', hp_base=106, ataque_base=110,
            defesa_base=90, ataque_especial_base=154, defesa_especial_base=90, velocidade_base=130,
            capture_rate=3, raridade='lendario', is_legendary=True,
        )
        self.charmander = EspeciePokemon.objects.create(
            pokeapi_id=4, nome='charmander', tipo_primario='fire', hp_base=39, ataque_base=52,
            defesa_base=43, ataque_especial_base=60, defesa_especial_base=50, velocidade_base=65,
        )
        self.tackle = Move.objects.create(pokeapi_id=33, nome='tackle', tipo='normal',
                                          categoria='fisico', poder=40, precisao=100)
        self.ember = Move.objects.create(pokeapi_id=52, nome='ember', tipo='fire',
                                         categoria='especial', poder=40, precisao=100)
        EspecieMovimento.objects.create(especie=self.rattata, movimento=self.tackle, nivel_aprendizado=1)
        EspecieMovimento.objects.create(especie=self.mewtwo, movimento=self.tackle, nivel_aprendizado=1)

        # Charmander nível 50 derruba um rattata nível 2 com um golpe
        self.forte = self._pokemon(self.charmander, 50, self.ember)
        self.settings = auto.get_settings(self.perfil)
        self.comum = Item.objects.get(kind='pokebola', rarity='comum')
        self.rara = Item.objects.get(kind='pokebola', rarity='raro')
        self.mitica = Item.objects.get(kind='pokebola', rarity='mitico')

    def _pokemon(self, especie, nivel, golpe, na_equipe=True):
        pokemon = PokemonCapturado.objects.create(
            jogador=self.perfil, especie=especie, nivel=nivel, experiencia=nivel ** 3, **ALTOS)
        pokemon.movimentos_atuais.set([golpe])
        if na_equipe:
            add_to_team(pokemon)
        return pokemon

    def _battle(self, species=None, level=2, ivs=None, lead=None):
        return start_wild_battle(self.perfil, lead or self.forte, species or self.rattata, level,
                                 ivs or BAIXOS)

    def _rules(self, **fields):
        for name, value in fields.items():
            setattr(self.settings, name, value)
        self.settings.save()


class AutoRulesTests(AutoTestBase):
    def test_padrao_para_em_lendario_e_mitico(self):
        self.assertTrue(auto.should_stop(self.settings, 'lendario', 'comum'))
        self.assertTrue(auto.should_stop(self.settings, 'comum', 'comum') is False)

    def test_parada_por_iv(self):
        self._rules(stop_species=[], stop_iv=['epico'])
        self.assertTrue(auto.should_stop(self.settings, 'comum', 'epico'))
        self.assertFalse(auto.should_stop(self.settings, 'mitico', 'raro'))

    def test_captura_usa_a_melhor_das_duas_regras(self):
        self._rules(capture_species={'raro': 'comum'}, capture_iv={'mitico': 'lendario'})
        self.assertEqual(auto.capture_ball_rarity(self.settings, 'raro', 'mitico'), 'lendario')
        self.assertEqual(auto.capture_ball_rarity(self.settings, 'raro', 'comum'), 'comum')
        self.assertIsNone(auto.capture_ball_rarity(self.settings, 'comum', 'comum'))

    def test_pokebola_cai_para_a_mais_fraca_e_nunca_a_mais_cara(self):
        give_item(self.perfil, self.comum, 2)
        give_item(self.perfil, self.mitica, 1)
        self.assertEqual(auto.pick_ball(self.perfil, 'raro'), self.comum)     # sem rara: usa a comum
        give_item(self.perfil, self.rara, 1)
        self.assertEqual(auto.pick_ball(self.perfil, 'raro'), self.rara)
        self.assertEqual(auto.pick_ball(self.perfil, 'mitico'), self.mitica)
        InventoryItem.objects.filter(player=self.perfil).exclude(item=self.mitica).delete()
        self.assertIsNone(auto.pick_ball(self.perfil, 'raro'))   # só tem a mítica: não gasta

    def test_salvar_ignora_valores_invalidos(self):
        auto.save_settings(self.perfil, ['raro', 'xyz'], ['mitico'],
                           {'comum': 'raro', 'raro': '', 'xyz': 'comum'}, {'epico': 'lol'}, '99')
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.stop_species, ['raro'])
        self.assertEqual(self.settings.stop_iv, ['mitico'])
        self.assertEqual(self.settings.capture_species, {'comum': 'raro'})
        self.assertEqual(self.settings.capture_iv, {})
        self.assertEqual(self.settings.encounters, auto.MAX_ENCOUNTERS)

    def test_golpe_que_derruba(self):
        battle = self._battle()
        mine, wild = auto._active(battle)
        from .services import to_combatant
        me, him = to_combatant(mine), to_combatant(wild)
        self.assertTrue(auto.could_knock_out(me, him, me.moves[0]))
        self.assertEqual(him.current_hp, him.max_hp)   # a estimativa não mexe na batalha
        self.assertFalse(auto.could_knock_out(him, me, STRUGGLE))


class AutoFightTests(AutoTestBase):
    def test_vence_no_automatico_e_ganha_moedas_e_xp(self):
        moedas = self.perfil.moedas
        result = auto.auto_fight(self._battle(), self.perfil, rng=FakeRng())
        self.assertEqual(result['outcome'], 'won')
        self.assertGreater(result['coins'], 0)
        self.assertGreater(result['xp'], 0)
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, moedas + result['coins'])
        self.assertEqual(Battle.objects.get(pk=result['battle_id']).status, 'finished')

    def test_captura_com_mitica_na_hora(self):
        give_item(self.perfil, self.mitica, 1)
        self._rules(capture_species={'comum': 'mitico'})
        result = auto.auto_fight(self._battle(), self.perfil, rng=FakeRng())
        self.assertEqual(result['outcome'], 'captured')
        self.assertEqual(result['balls'], [self.mitica.name])
        self.assertEqual(item_quantity(self.perfil, self.mitica), 0)
        caught = PokemonCapturado.objects.get(pk=result['caught_id'])
        self.assertEqual(caught.especie, self.rattata)

    def test_captura_com_pokebola_mais_fraca_quando_acaba_a_escolhida(self):
        give_item(self.perfil, self.comum, 3)
        self._rules(capture_iv={'comum': 'raro'})   # pediu rara, só tem comum
        # random 0.1: a captura dá certo (chance de 1/3 com HP cheio, porque o golpe derrubaria)
        result = auto.auto_fight(self._battle(), self.perfil, rng=FakeRng(random_value=0.1))
        self.assertEqual(result['outcome'], 'captured')
        self.assertEqual(result['balls'], [self.comum.name])
        self.assertEqual(item_quantity(self.perfil, self.comum), 2)

    def test_sem_pokebola_luta_para_vencer(self):
        self._rules(capture_species={'comum': 'comum'})
        result = auto.auto_fight(self._battle(), self.perfil, rng=FakeRng())
        self.assertEqual(result['outcome'], 'won')
        self.assertEqual(result['balls'], [])
        self.assertTrue(result['notes'])

    def test_pokebolas_acabam_e_ele_vence(self):
        give_item(self.perfil, self.comum, 2)
        self._rules(capture_species={'comum': 'comum'})
        # random 0.5: a pokébola sempre falha (chance 1/3); depois das 2, vence lutando
        result = auto.auto_fight(self._battle(), self.perfil, rng=FakeRng())
        self.assertEqual(result['outcome'], 'won')
        self.assertEqual(len(result['balls']), 2)
        self.assertEqual(item_quantity(self.perfil, self.comum), 0)

    def test_ultimo_da_equipe_com_pouco_hp_para_de_jogar_pokebola(self):
        give_item(self.perfil, self.comum, 5)
        self._rules(capture_species={'comum': 'comum'})
        battle = self._battle()
        mine, _ = auto._active(battle)
        mine.current_hp = mine.current_hp // 4
        mine.save(update_fields=['current_hp'])
        result = auto.auto_fight(battle, self.perfil, rng=FakeRng())
        self.assertEqual(result['outcome'], 'won')
        self.assertEqual(result['balls'], [])
        self.assertEqual(item_quantity(self.perfil, self.comum), 5)
        self.assertTrue(any('não perder a equipe' in note for note in result['notes']))

    def test_equipe_fraca_perde_e_a_pokelure_se_perde(self):
        lure = Item.objects.get(kind='pokelure', rarity='comum')
        give_item(self.perfil, lure, 1)
        activate_lure(self.perfil, lure)
        fraco = self._pokemon(self.rattata, 2, self.tackle, na_equipe=False)
        self.forte.posicao_equipe = None
        self.forte.save()
        add_to_team(fraco)
        result = auto.auto_fight(self._battle(species=self.charmander, level=50, lead=fraco),
                                 self.perfil, rng=FakeRng())
        self.assertEqual(result['outcome'], 'lost')
        self.assertIsNone(active_lure(self.perfil))
        self.assertTrue(any('pokelure' in note for note in result['notes']))
        fraco.refresh_from_db()
        self.assertTrue(fraco.desmaiado)


class RunAutoTests(AutoTestBase):
    def setUp(self):
        super().setUp()
        level = patch('battles.auto.roll_wild_level', return_value=2)   # selvagem sempre nível 2
        level.start()
        self.addCleanup(level.stop)

    def _encounters(self, *encounters):
        """Troca o sorteio do selvagem por uma lista fixa de (espécie, ivs)."""
        values = [(species, ivs, None) for species, ivs in encounters]
        return patch('battles.auto.roll_wild_encounter', side_effect=values)

    def test_varios_encontros_e_resumo(self):
        with self._encounters((self.rattata, BAIXOS), (self.rattata, BAIXOS), (self.rattata, BAIXOS)):
            run = auto.run_auto(self.perfil, 3, rng=FakeRng())
        self.assertEqual(run.stop_reason, 'done')
        self.assertEqual(len(run.results), 3)
        totals = run.totals
        self.assertEqual(totals['won'], 3)
        self.assertGreater(totals['coins'], 0)
        self.assertFalse(Battle.objects.filter(status='active').exists())

    def test_para_no_lendario_e_deixa_a_batalha_aberta(self):
        with self._encounters((self.rattata, BAIXOS), (self.mewtwo, BAIXOS), (self.rattata, BAIXOS)):
            run = auto.run_auto(self.perfil, 3, rng=FakeRng())
        self.assertEqual(run.stop_reason, 'stop_rule')
        self.assertEqual([r['outcome'] for r in run.results], ['won', 'stopped'])
        self.assertEqual(run.stopped_battle.status, 'active')
        self.assertEqual(run.results[-1]['species'], 'mewtwo')

    def test_para_por_iv(self):
        self._rules(stop_species=[], stop_iv=['mitico'])
        with self._encounters((self.rattata, ALTOS)):
            run = auto.run_auto(self.perfil, 2, rng=FakeRng())
        self.assertEqual(run.stop_reason, 'stop_rule')

    def test_parar_vence_capturar(self):
        give_item(self.perfil, self.mitica, 1)
        self._rules(capture_species={'lendario': 'mitico'})
        with self._encounters((self.mewtwo, BAIXOS)):
            run = auto.run_auto(self.perfil, 1, rng=FakeRng())
        self.assertEqual(run.results[0]['outcome'], 'stopped')
        self.assertEqual(item_quantity(self.perfil, self.mitica), 1)

    def test_equipe_desmaiada_nao_comeca(self):
        faint(self.forte)
        with self.assertRaises(BattleError):
            auto.run_auto(self.perfil, 3)

    def test_batalha_em_andamento_nao_comeca(self):
        self._battle()
        with self.assertRaises(BattleError):
            auto.run_auto(self.perfil, 3)


class AutoViewTests(AutoTestBase):
    def setUp(self):
        super().setUp()
        level = patch('battles.auto.roll_wild_level', return_value=2)
        level.start()
        self.addCleanup(level.stop)
        self.client.force_login(self.perfil.usuario)

    def test_pagina_e_salvar_regras(self):
        page = self.client.get(reverse('auto_battle'))
        self.assertContains(page, 'COMEÇAR AUTO-BATALHA')
        self.assertContains(page, 'AUTO-SELECIONAR EQUIPE')
        response = self.client.post(reverse('auto_battle'), {
            'stop_species': ['mitico'], 'stop_iv': ['lendario'],
            'capture_species_raro': 'epico', 'capture_iv_epico': 'comum', 'encounters': '5',
        })
        self.assertRedirects(response, reverse('auto_battle'))
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.stop_species, ['mitico'])
        self.assertEqual(self.settings.capture_species, {'raro': 'epico'})
        self.assertEqual(self.settings.capture_iv, {'epico': 'comum'})
        self.assertEqual(self.settings.encounters, 5)

    def test_rodada_e_resumo(self):
        with patch('battles.auto.roll_wild_encounter', return_value=(self.rattata, BAIXOS, None)):
            response = self.client.post(reverse('auto_battle_start'), {'encounters': '2'})
        run = AutoBattleRun.objects.get()
        self.assertRedirects(response, reverse('auto_battle_summary', args=[run.pk]))
        page = self.client.get(reverse('auto_battle_summary', args=[run.pk]))
        self.assertContains(page, 'rattata')
        self.assertContains(page, 'Venceu')

    def test_resumo_de_outro_jogador_da_404(self):
        outro = User.objects.create_user('gary', password='x').perfiljogador
        run = AutoBattleRun.objects.create(player=outro, requested=1)
        self.assertEqual(self.client.get(reverse('auto_battle_summary', args=[run.pk])).status_code, 404)

    def test_rodada_com_batalha_aberta_volta_para_ela(self):
        battle = self._battle()
        response = self.client.post(reverse('auto_battle_start'), {'encounters': '2'})
        self.assertRedirects(response, reverse('battle_detail', args=[battle.pk]))

    def test_botao_auto_na_batalha(self):
        battle = self._battle()
        page = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(page, reverse('battle_auto', args=[battle.pk]))
        response = self.client.post(reverse('battle_auto', args=[battle.pk]))
        self.assertRedirects(response, reverse('battle_detail', args=[battle.pk]))
        battle.refresh_from_db()
        self.assertNotEqual(battle.status, 'active')

    # ---------- cutscene de 10 s (static/js/auto-cutscene.js) ----------
    # ⚠ assertRedirects busca a página de destino e isso já consome a cutscene: aqui usamos
    #   fetch_redirect_response=False para olhar o primeiro GET de verdade.

    def test_cutscene_aparece_so_uma_vez_no_resumo(self):
        with patch('battles.auto.roll_wild_encounter', return_value=(self.rattata, BAIXOS, None)):
            response = self.client.post(reverse('auto_battle_start'), {'encounters': '2'})
        run = AutoBattleRun.objects.get()
        self.assertRedirects(response, reverse('auto_battle_summary', args=[run.pk]),
                             fetch_redirect_response=False)
        first = self.client.get(reverse('auto_battle_summary', args=[run.pk]))
        self.assertEqual(len(first.context['auto_cutscene']), 2)   # um por encontro
        self.assertContains(first, 'id="auto-cutscene-data"')
        self.assertEqual(first.context['auto_cutscene'][0]['outcome'], 'won')
        again = self.client.get(reverse('auto_battle_summary', args=[run.pk]))   # recarregou
        self.assertEqual(again.context['auto_cutscene'], [])
        self.assertNotContains(again, 'id="auto-cutscene-data"')

    def test_cutscene_ignora_encontro_que_parou(self):
        from battles.views import _queue_auto_cutscene
        request = type('R', (), {'session': {}})()
        _queue_auto_cutscene(request, 'run', 1, [{'outcome': 'stopped', 'outcome_label': 'Parou'}])
        self.assertEqual(request.session, {})   # não lutou: sem cutscene

    def test_cutscene_do_botao_auto(self):
        battle = self._battle()
        response = self.client.post(reverse('battle_auto', args=[battle.pk]))
        self.assertRedirects(response, reverse('battle_detail', args=[battle.pk]),
                             fetch_redirect_response=False)
        page = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertEqual(len(page.context['auto_cutscene']), 1)
        self.assertContains(page, 'id="auto-cutscene-data"')
        self.assertEqual(self.client.get(reverse('battle_detail', args=[battle.pk])).context['auto_cutscene'], [])
