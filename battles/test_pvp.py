"""
Testes do PvP 1v1 (battles/pvp.py): desafio, aposta, turnos dos dois jogadores, troca,
desmaio + escolha de quem entra, Roar/U-turn, W.O., desistência e segurança das views.

Como rodar:  python manage.py test battles
"""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from pokedex.models import EspeciePokemon, Move, PokemonCapturado
from pokedex.team import add_to_team, faint

from . import pvp
from .models import Battle, PvpChallenge
from .tests import IV_KEYS_TESTE, FakeRng


class PvpTests(TestCase):
    def setUp(self):
        self.ash = self._player('ash')
        self.gary = self._player('gary')
        self.rattata = self._species(19, 'rattata', 'normal', 30, 56, 35, 25, 35, 72)
        self.charmander = self._species(4, 'charmander', 'fire', 39, 52, 43, 60, 50, 65)
        self.squirtle = self._species(7, 'squirtle', 'water', 44, 48, 65, 50, 64, 43)
        self.tackle = self._move(33, 'tackle', 'normal', 'fisico', 40)
        self.ember = self._move(52, 'ember', 'fire', 'especial', 40)
        self.growl = self._move(45, 'growl', 'normal', 'status', None)
        self.roar = self._move(46, 'roar', 'normal', 'status', None, prioridade=-6)
        self.u_turn = self._move(369, 'u-turn', 'bug', 'fisico', 70)

        # ash: Charmander nv 50 + Squirtle nv 50; gary: dois Rattatas nv 2 (caem com um golpe)
        self.char = self._pokemon(self.ash, self.charmander, 50, [self.ember, self.roar, self.u_turn])
        self.squi = self._pokemon(self.ash, self.squirtle, 50, [self.tackle])
        self.rat1 = self._pokemon(self.gary, self.rattata, 2, [self.tackle, self.growl], 'Rato1')
        self.rat2 = self._pokemon(self.gary, self.rattata, 2, [self.tackle], 'Rato2')

    # ---------- ajudantes ----------

    def _player(self, name):
        perfil = User.objects.create_user(name, password='x').perfiljogador
        perfil.inicial_escolhido = True
        perfil.moedas = 500
        perfil.save(update_fields=['inicial_escolhido', 'moedas'])
        return perfil

    def _species(self, pid, nome, tipo, hp, atk, df, spa, spd, spe):
        return EspeciePokemon.objects.create(
            pokeapi_id=pid, nome=nome, tipo_primario=tipo, hp_base=hp, ataque_base=atk,
            defesa_base=df, ataque_especial_base=spa, defesa_especial_base=spd, velocidade_base=spe)

    def _move(self, pid, nome, tipo, categoria, poder, prioridade=0):
        return Move.objects.create(pokeapi_id=pid, nome=nome, tipo=tipo, categoria=categoria,
                                   poder=poder, precisao=100 if poder else None, pp=20,
                                   prioridade=prioridade,
                                   alvo='selected-pokemon' if poder or nome == 'roar' else 'all-opponents')

    def _pokemon(self, perfil, especie, nivel, golpes, apelido=None):
        pokemon = PokemonCapturado.objects.create(
            jogador=perfil, especie=especie, nivel=nivel, experiencia=nivel ** 3, apelido=apelido,
            **{key: 31 for key in IV_KEYS_TESTE})
        pokemon.movimentos_atuais.set(golpes)
        add_to_team(pokemon)
        return pokemon

    def _battle(self, wager=0):
        challenge = pvp.create_challenge(self.ash, 'gary', wager)
        return pvp.accept_challenge(challenge.pk, self.gary)

    def _part(self, battle, pokemon):
        return battle.participants.get(captured_pokemon=pokemon)

    # ---------- desafio e aposta ----------

    def test_desafio_e_aceite_cobram_a_aposta_e_criam_a_equipe(self):
        battle = self._battle(wager=100)
        self.ash.refresh_from_db()
        self.gary.refresh_from_db()
        self.assertEqual((self.ash.moedas, self.gary.moedas), (400, 400))
        self.assertEqual(battle.mode, 'pvp')
        self.assertEqual(battle.participants.count(), 4)
        self.assertEqual(battle.participants.filter(active=True).count(), 2)
        self.assertTrue(self._part(battle, self.char).active)
        self.assertFalse(self._part(battle, self.squi).entered)

    def test_regras_do_desafio(self):
        with self.assertRaises(pvp.PvpError):
            pvp.create_challenge(self.ash, 'ash')          # a si mesmo
        with self.assertRaises(pvp.PvpError):
            pvp.create_challenge(self.ash, 'misty')        # não existe
        with self.assertRaises(pvp.PvpError):
            pvp.create_challenge(self.ash, 'gary', 9999)   # aposta acima do máximo / sem moedas
        pvp.create_challenge(self.ash, 'gary')
        with self.assertRaises(pvp.PvpError):
            pvp.create_challenge(self.gary, 'ash')         # já há um pendente entre os dois

    def test_so_o_desafiado_aceita_e_desafio_expira(self):
        challenge = pvp.create_challenge(self.ash, 'gary')
        with self.assertRaises(pvp.PvpError):
            pvp.accept_challenge(challenge.pk, self.ash)
        PvpChallenge.objects.filter(pk=challenge.pk).update(
            created_at=timezone.now() - timedelta(minutes=pvp.CHALLENGE_MINUTES + 1))
        with self.assertRaises(pvp.PvpError):
            pvp.accept_challenge(challenge.pk, self.gary)

    def test_desmaiado_nao_entra_na_batalha(self):
        faint(self.rat1)
        battle = self._battle()
        self.assertEqual(battle.participants.filter(side=2).count(), 1)
        self.assertEqual(battle.participants.get(side=2).captured_pokemon, self.rat2)

    # ---------- turnos ----------

    def test_turno_so_resolve_quando_os_dois_escolhem(self):
        battle = self._battle()
        self.assertFalse(pvp.submit_action(battle, self.ash, self.ember, rng=FakeRng()))
        battle.refresh_from_db()
        self.assertEqual(battle.turn, 1)
        self.assertEqual(pvp.waiting_on(battle), [2])
        with self.assertRaises(pvp.PvpError):
            pvp.submit_action(battle, self.ash, self.ember, rng=FakeRng())   # não escolhe duas vezes
        self.assertTrue(pvp.submit_action(battle, self.gary, self.tackle, rng=FakeRng()))
        battle.refresh_from_db()
        # Charmander é mais rápido e derruba o Rato1: gary precisa escolher quem entra
        self.assertEqual(battle.pending_switch, [2])
        self.assertEqual(self._part(battle, self.rat1).current_hp, 0)
        with self.assertRaises(pvp.PvpError):
            pvp.submit_action(battle, self.ash, self.ember, rng=FakeRng())

        pvp.choose_replacement(battle, self.gary, self._part(battle, self.rat2).pk)
        battle.refresh_from_db()
        self.assertEqual(battle.pending_switch, [])
        self.assertTrue(self._part(battle, self.rat2).active)
        self.assertIn('switch', battle.actions.values_list('kind', flat=True))

    def test_vitoria_da_xp_aposta_e_ninguem_desmaia_no_centro(self):
        battle = self._battle(wager=50)
        pvp.submit_action(battle, self.ash, self.ember, rng=FakeRng())
        pvp.submit_action(battle, self.gary, self.tackle, rng=FakeRng())
        pvp.choose_replacement(battle, self.gary, self._part(battle, self.rat2).pk)
        pvp.submit_action(battle, self.ash, self.ember, rng=FakeRng())
        pvp.submit_action(battle, self.gary, self.tackle, rng=FakeRng())
        battle.refresh_from_db()
        self.assertEqual((battle.status, battle.winner_side), ('finished', 1))
        self.ash.refresh_from_db()
        self.gary.refresh_from_db()
        self.assertEqual((self.ash.moedas, self.gary.moedas), (550, 450))
        self.assertGreater(self._part(battle, self.char).xp_gained, 0)
        self.assertGreater(self._part(battle, self.rat1).xp_gained, 0)
        self.assertEqual(self._part(battle, self.squi).xp_gained, 0)   # não entrou
        self.rat1.refresh_from_db()
        self.assertFalse(self.rat1.desmaiado)   # PvP não manda ninguém para o Centro

    def test_troca_voluntaria_acontece_antes_do_golpe(self):
        battle = self._battle()
        pvp.submit_action(battle, self.ash, switch_to=self._part(battle, self.squi).pk, rng=FakeRng())
        pvp.submit_action(battle, self.gary, self.tackle, rng=FakeRng())
        battle.refresh_from_db()
        squi = self._part(battle, self.squi)
        self.assertTrue(squi.active)
        self.assertFalse(self._part(battle, self.char).active)
        self.assertLess(squi.current_hp, squi.level * 2 + 200)   # o Tackle acertou quem entrou
        kinds = list(battle.actions.filter(turn=1).values_list('kind', flat=True))
        self.assertEqual(kinds[0], 'switch')

    def test_nao_troca_para_pokemon_de_outro_jogador_nem_desmaiado(self):
        battle = self._battle()
        with self.assertRaises(pvp.PvpError):
            pvp.submit_action(battle, self.ash, switch_to=self._part(battle, self.rat2).pk)
        with self.assertRaises(pvp.PvpError):
            pvp.submit_action(battle, self.ash, switch_to=self._part(battle, self.char).pk)  # em campo
        with self.assertRaises(pvp.BattleError):
            pvp.submit_action(battle, self.ash, self.tackle)   # golpe que o Charmander não conhece

    def test_roar_arrasta_um_reserva(self):
        battle = self._battle()
        pvp.submit_action(battle, self.ash, self.roar, rng=FakeRng())
        pvp.submit_action(battle, self.gary, self.growl, rng=FakeRng())
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'active')
        self.assertTrue(self._part(battle, self.rat2).active)
        self.assertFalse(self._part(battle, self.rat1).active)

    def test_u_turn_troca_quem_usou(self):
        # Rato1 com muito HP para aguentar o U-turn: sobe o nível só nesta batalha
        battle = self._battle()
        rat1 = self._part(battle, self.rat1)
        rat1.level, rat1.current_hp = 100, 300
        rat1.save()
        PokemonCapturado.objects.filter(pk=self.rat1.pk).update(nivel=100)
        pvp.submit_action(battle, self.ash, self.u_turn, rng=FakeRng())
        pvp.submit_action(battle, self.gary, self.growl, rng=FakeRng())
        battle.refresh_from_db()
        self.assertTrue(self._part(battle, self.squi).active)
        self.assertFalse(self._part(battle, self.char).active)

    def test_wo_e_desistencia(self):
        battle = self._battle(wager=10)
        with self.assertRaises(pvp.PvpError):
            pvp.claim_timeout(battle, self.ash)   # prazo ainda não acabou
        pvp.submit_action(battle, self.ash, self.ember, rng=FakeRng())
        Battle.objects.filter(pk=battle.pk).update(turn_deadline=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(pvp.PvpError):
            pvp.claim_timeout(battle, self.gary)  # quem não jogou não pede W.O.
        pvp.claim_timeout(battle, self.ash)
        battle.refresh_from_db()
        self.assertEqual((battle.winner_side, battle.end_reason), (1, 'timeout'))
        self.assertEqual(self._part(battle, self.char).xp_gained, 0)   # W.O. cedo: sem XP

        battle2 = self._battle()
        pvp.forfeit(battle2, self.ash)
        battle2.refresh_from_db()
        self.assertEqual((battle2.winner_side, battle2.end_reason), (2, 'forfeit'))

    # ---------- views ----------

    def test_views_so_deixam_quem_esta_na_batalha(self):
        battle = self._battle()
        intruso = self._player('misty')
        self.client.force_login(intruso.usuario)
        self.assertEqual(self.client.get(reverse('battle_detail', args=[battle.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('pvp_forfeit', args=[battle.pk])).status_code, 404)

        self.client.force_login(self.gary.usuario)
        page = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(page, 'Rato1')
        self.assertNotContains(page, 'u turn')   # os golpes do oponente não aparecem
        state = self.client.get(reverse('pvp_state', args=[battle.pk])).json()
        self.assertEqual(state['status'], 'active')
        self.client.post(reverse('battle_choose_move', args=[battle.pk]), {'move': self.tackle.pk})
        self.assertTrue(self._part(battle, self.rat1).has_chosen)

    def test_auto_e_fugir_nao_funcionam_no_pvp(self):
        battle = self._battle()
        self.client.force_login(self.ash.usuario)
        self.client.post(reverse('battle_auto', args=[battle.pk]))
        self.client.post(reverse('battle_flee', args=[battle.pk]))
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'active')
        self.assertEqual(battle.turn, 1)
