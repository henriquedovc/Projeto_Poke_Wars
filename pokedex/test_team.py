"""
Testes da equipe e do Centro Pokémon (fase 4).

Como rodar:  python manage.py test pokedex
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import EspeciePokemon, PokemonCapturado
from .services import capturar_pokemon
from .starter import choose_starter
from .team import (FREE_HEAL_MINUTES, TEAM_SIZE, TeamError, add_to_team, faint, fainted,
                   heal_cost, heal_now, move_in_team, next_ready, remove_from_team, team)


class TeamTestBase(TestCase):
    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.perfil.inicial_escolhido = True
        self.perfil.save(update_fields=['inicial_escolhido'])
        self.especie = EspeciePokemon.objects.create(
            pokeapi_id=19, nome='rattata', tipo_primario='normal', hp_base=30, ataque_base=56,
            defesa_base=35, ataque_especial_base=25, defesa_especial_base=35, velocidade_base=72,
        )

    def novo(self, nivel=5, perfil=None):
        return PokemonCapturado.objects.create(jogador=perfil or self.perfil, especie=self.especie,
                                               nivel=nivel)

    def ordem(self):
        return [p.pk for p in team(self.perfil)]


class TeamRulesTests(TeamTestBase):
    def test_adicionar_vai_para_o_fim(self):
        a, b = self.novo(), self.novo()
        add_to_team(a)
        add_to_team(b)
        self.assertEqual(self.ordem(), [a.pk, b.pk])
        self.assertEqual(b.posicao_equipe, 2)

    def test_limite_de_6(self):
        for _ in range(TEAM_SIZE):
            add_to_team(self.novo())
        with self.assertRaises(TeamError):
            add_to_team(self.novo())

    def test_nao_adiciona_duas_vezes(self):
        a = self.novo()
        add_to_team(a)
        with self.assertRaises(TeamError):
            add_to_team(a)

    def test_remover_fecha_o_buraco(self):
        a, b, c = self.novo(), self.novo(), self.novo()
        for p in (a, b, c):
            add_to_team(p)
        remove_from_team(b)
        self.assertEqual(self.ordem(), [a.pk, c.pk])
        c.refresh_from_db()
        self.assertEqual(c.posicao_equipe, 2)
        b.refresh_from_db()
        self.assertIsNone(b.posicao_equipe)

    def test_subir_e_descer(self):
        a, b, c = self.novo(), self.novo(), self.novo()
        for p in (a, b, c):
            add_to_team(p)
        move_in_team(c, -1)
        self.assertEqual(self.ordem(), [a.pk, c.pk, b.pk])
        move_in_team(a, +1)
        self.assertEqual(self.ordem(), [c.pk, a.pk, b.pk])
        move_in_team(c, -1)   # já é o primeiro: nada muda
        self.assertEqual(self.ordem(), [c.pk, a.pk, b.pk])

    def test_inicial_entra_na_equipe(self):
        perfil = User.objects.create_user('misty', password='x').perfiljogador
        bulbasaur = EspeciePokemon.objects.create(
            pokeapi_id=1, nome='bulbasaur', tipo_primario='grass', hp_base=45, ataque_base=49,
            defesa_base=49, ataque_especial_base=65, defesa_especial_base=65, velocidade_base=45,
        )
        pokemon = choose_starter(perfil, bulbasaur)
        pokemon.refresh_from_db()
        self.assertEqual(pokemon.posicao_equipe, 1)

    def test_gacha_entra_na_equipe_so_se_tiver_vaga(self):
        for _ in range(TEAM_SIZE - 1):
            add_to_team(self.novo())
        sexto = capturar_pokemon(self.perfil, self.especie.pk)
        setimo = capturar_pokemon(self.perfil, self.especie.pk)
        self.assertEqual(sexto.posicao_equipe, 6)
        self.assertIsNone(setimo.posicao_equipe)


class FaintAndHealTests(TeamTestBase):
    def test_desmaio_dura_10_minutos(self):
        a = self.novo()
        faint(a)
        self.assertTrue(a.desmaiado)
        a.desmaiado_ate = timezone.now() - timedelta(seconds=1)   # o tempo passou: curado de graça
        a.save()
        self.assertFalse(a.desmaiado)
        self.assertNotIn(a, fainted(self.perfil))
        self.assertEqual(FREE_HEAL_MINUTES, 10)

    def test_proximo_pronto_pula_desmaiados(self):
        a, b, c = self.novo(), self.novo(), self.novo()
        for p in (a, b, c):
            add_to_team(p)
        faint(a)
        self.assertEqual(next_ready(self.perfil), b)
        self.assertEqual(next_ready(self.perfil, exclude_ids=[b.pk]), c)
        faint(c)
        self.assertIsNone(next_ready(self.perfil, exclude_ids=[b.pk]))

    def test_custo_da_cura(self):
        self.assertEqual(heal_cost(self.novo(nivel=30)), 50)   # 20 + 30

    def test_curar_na_hora_gasta_moedas(self):
        a = self.novo(nivel=10)
        faint(a)
        moedas = self.perfil.moedas
        custo = heal_now(self.perfil, [a])
        self.assertEqual(custo, 30)
        self.assertEqual(self.perfil.moedas, moedas - 30)
        a.refresh_from_db()
        self.assertFalse(a.desmaiado)

    def test_sem_moedas_ninguem_e_curado(self):
        a, b = self.novo(nivel=10), self.novo(nivel=10)
        faint(a)
        faint(b)
        self.perfil.moedas = 59   # precisa de 60
        self.perfil.save(update_fields=['moedas'])
        with self.assertRaises(TeamError):
            heal_now(self.perfil, [a, b])
        a.refresh_from_db()
        self.assertTrue(a.desmaiado)
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.moedas, 59)

    def test_nao_cura_quem_nao_desmaiou(self):
        with self.assertRaises(TeamError):
            heal_now(self.perfil, [self.novo()])


class TeamViewTests(TeamTestBase):
    def setUp(self):
        super().setUp()
        self.client.login(username='ash', password='x')

    def test_pagina_da_equipe(self):
        a, b = self.novo(nivel=7), self.novo(nivel=3)
        add_to_team(a)
        faint(a)
        pagina = self.client.get(reverse('team'))
        self.assertContains(pagina, 'DESMAIADO')
        self.assertContains(pagina, 'ADICIONAR')   # b está fora da equipe
        self.assertContains(pagina, '1 / 6')

    def test_botoes_da_equipe(self):
        a, b = self.novo(), self.novo()
        self.client.post(reverse('team_change', args=[a.pk, 'adicionar']))
        self.client.post(reverse('team_change', args=[b.pk, 'adicionar']))
        self.client.post(reverse('team_change', args=[b.pk, 'subir']))
        self.assertEqual(self.ordem(), [b.pk, a.pk])
        self.client.post(reverse('team_change', args=[b.pk, 'remover']))
        self.assertEqual(self.ordem(), [a.pk])

    def test_volta_para_a_ficha(self):
        a = self.novo()
        destino = reverse('pokemon_detail', args=[a.pk])
        resposta = self.client.post(reverse('team_change', args=[a.pk, 'adicionar']), {'next': destino})
        self.assertRedirects(resposta, destino)
        self.assertContains(self.client.get(destino), 'TIRAR DA EQUIPE')

    def test_nao_mexe_no_pokemon_de_outro(self):
        outro = User.objects.create_user('gary', password='x').perfiljogador
        dele = self.novo(perfil=outro)
        resposta = self.client.post(reverse('team_change', args=[dele.pk, 'adicionar']))
        self.assertEqual(resposta.status_code, 404)

    def test_acao_invalida(self):
        a = self.novo()
        resposta = self.client.post(reverse('team_change', args=[a.pk, 'voar']))
        self.assertEqual(resposta.status_code, 404)

    def test_centro_pokemon(self):
        a, b = self.novo(nivel=10), self.novo(nivel=20)
        faint(a)
        faint(b)
        pagina = self.client.get(reverse('pokemon_center'))
        self.assertContains(pagina, 'CURAR TODOS')
        self.assertContains(pagina, '70')   # 30 + 40

        self.client.post(reverse('pokemon_center_heal'), {'pokemon': a.pk})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertFalse(a.desmaiado)
        self.assertTrue(b.desmaiado)

        self.client.post(reverse('pokemon_center_heal'))   # cura todos
        b.refresh_from_db()
        self.assertFalse(b.desmaiado)
        pagina = self.client.get(reverse('pokemon_center'))
        self.assertContains(pagina, 'Todos prontos!')

    def test_centro_sem_moedas(self):
        a = self.novo(nivel=10)
        faint(a)
        self.perfil.moedas = 0
        self.perfil.save(update_fields=['moedas'])
        resposta = self.client.post(reverse('pokemon_center_heal'), {'pokemon': a.pk}, follow=True)
        self.assertContains(resposta, 'Moedas insuficientes')
        a.refresh_from_db()
        self.assertTrue(a.desmaiado)


class HealSceneTests(TeamTestBase):
    """Cena do Centro: a animação só é pedida no 1º GET depois de uma cura que deu certo."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.perfil.usuario)

    def test_cena_aparece_parada(self):
        pagina = self.client.get(reverse('pokemon_center'))
        self.assertContains(pagina, 'data-heal-scene')
        self.assertContains(pagina, 'data-heal-count="0"')
        self.assertContains(pagina, 'class="heal-scene__art"')

    def test_cura_pede_animacao_uma_vez(self):
        a, b = self.novo(), self.novo()
        faint(a)
        faint(b)
        pagina = self.client.post(reverse('pokemon_center_heal'), follow=True)   # cura os 2
        self.assertContains(pagina, 'data-heal-count="2"')
        pagina = self.client.get(reverse('pokemon_center'))   # recarregar não repete
        self.assertContains(pagina, 'data-heal-count="0"')

    def test_id_vai_em_input_hidden(self):
        """O id vai num input hidden: o JS desliga o botão e o POST não pode virar 'curar todos'."""
        a = self.novo()
        faint(a)
        pagina = self.client.get(reverse('pokemon_center'))
        self.assertContains(pagina, f'<input type="hidden" name="pokemon" value="{a.pk}">', html=True)

    def test_cura_recusada_nao_anima(self):
        a = self.novo()
        faint(a)
        self.perfil.moedas = 0
        self.perfil.save(update_fields=['moedas'])
        pagina = self.client.post(reverse('pokemon_center_heal'), {'pokemon': a.pk}, follow=True)
        self.assertContains(pagina, 'data-heal-count="0"')


class AutoSelectTeamTests(TeamTestBase):
    """Fase 6: AUTO-SELECIONAR monta a equipe com os 6 não desmaiados de maior soma de status."""

    def test_maiores_status_em_ordem_e_sem_desmaiados(self):
        from .team import auto_select_team, stat_total
        pokemons = [self.novo(nivel=n) for n in (5, 40, 12, 30, 8, 25, 18, 50)]
        desmaiado = pokemons[-1]            # o mais forte, mas desmaiado: fica de fora
        faint(desmaiado)
        add_to_team(pokemons[0])            # o mais fraco estava na equipe: sai
        equipe = auto_select_team(self.perfil)
        self.assertEqual([p.nivel for p in equipe], [40, 30, 25, 18, 12, 8])
        self.assertEqual(self.ordem(), [p.pk for p in equipe])
        self.assertEqual([p.posicao_equipe for p in team(self.perfil)], [1, 2, 3, 4, 5, 6])
        pokemons[0].refresh_from_db()
        self.assertIsNone(pokemons[0].posicao_equipe)
        self.assertGreater(stat_total(equipe[0]), stat_total(equipe[1]))

    def test_iv_conta_no_mesmo_nivel(self):
        from .team import auto_select_team
        fraco = self.novo(nivel=20)
        forte = PokemonCapturado.objects.create(jogador=self.perfil, especie=self.especie, nivel=20,
                                                iv_hp=31, iv_ataque=31, iv_velocidade=31)
        self.assertEqual([p.pk for p in auto_select_team(self.perfil)], [forte.pk, fraco.pk])

    def test_todos_desmaiados(self):
        from .team import auto_select_team
        faint(self.novo())
        with self.assertRaises(TeamError):
            auto_select_team(self.perfil)

    def test_botao(self):
        self.client.force_login(self.perfil.usuario)
        a, b = self.novo(nivel=3), self.novo(nivel=9)
        response = self.client.post(reverse('team_auto_select'))
        self.assertRedirects(response, reverse('team'))
        self.assertEqual(self.ordem(), [b.pk, a.pk])
        page = self.client.get(reverse('team'))
        self.assertContains(page, 'AUTO-SELECIONAR EQUIPE')
        self.assertContains(page, reverse('auto_battle'))
