"""
Testes da equipe na batalha selvagem (fase 4): quando o pokemon do jogador desmaia,
o próximo da equipe entra; perder = a equipe inteira desmaiou.

Como rodar:  python manage.py test battles
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from pokedex.models import EspecieMovimento, EspeciePokemon, Move, PokemonCapturado
from pokedex.team import add_to_team, faint

from .models import Battle
from .services import BattleError, choose_move, flee, start_wild_battle
from .tests import IV_KEYS_TESTE, FakeRng


class TeamBattleTests(TestCase):
    def setUp(self):
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.perfil.inicial_escolhido = True
        self.perfil.save(update_fields=['inicial_escolhido'])

        self.rattata = EspeciePokemon.objects.create(
            pokeapi_id=19, nome='rattata', tipo_primario='normal', hp_base=30, ataque_base=56,
            defesa_base=35, ataque_especial_base=25, defesa_especial_base=35, velocidade_base=72,
        )
        self.squirtle = EspeciePokemon.objects.create(
            pokeapi_id=7, nome='squirtle', tipo_primario='water', hp_base=44, ataque_base=48,
            defesa_base=65, ataque_especial_base=50, defesa_especial_base=64, velocidade_base=43,
        )
        self.charmander = EspeciePokemon.objects.create(
            pokeapi_id=4, nome='charmander', tipo_primario='fire', hp_base=39, ataque_base=52,
            defesa_base=43, ataque_especial_base=60, defesa_especial_base=50, velocidade_base=65,
        )
        self.tackle = Move.objects.create(pokeapi_id=33, nome='tackle', tipo='normal',
                                          categoria='fisico', poder=40, precisao=100)
        self.water_gun = Move.objects.create(pokeapi_id=55, nome='water-gun', tipo='water',
                                             categoria='especial', poder=40, precisao=100)
        self.ember = Move.objects.create(pokeapi_id=52, nome='ember', tipo='fire',
                                         categoria='especial', poder=40, precisao=100)
        EspecieMovimento.objects.create(especie=self.charmander, movimento=self.ember,
                                        nivel_aprendizado=1)

        # Dois rattatas nível 2 (o Charmander nível 50 derruba cada um com um golpe)
        self.fraco1 = self._pokemon(self.rattata, 2, self.tackle, apelido='Rato1')
        self.fraco2 = self._pokemon(self.rattata, 2, self.tackle, apelido='Rato2')

    def _pokemon(self, especie, nivel, golpe, apelido=None, na_equipe=True):
        pokemon = PokemonCapturado.objects.create(
            jogador=self.perfil, especie=especie, nivel=nivel, experiencia=nivel ** 3,
            apelido=apelido, **{key: 31 for key in IV_KEYS_TESTE},
        )
        pokemon.movimentos_atuais.set([golpe])
        if na_equipe:
            add_to_team(pokemon)
        return pokemon

    def _start(self, lead=None, level=50):
        return start_wild_battle(self.perfil, lead or self.fraco1, self.charmander, level,
                                 wild_ivs={key: 15 for key in IV_KEYS_TESTE})

    def _turn(self, battle, move):
        acoes = choose_move(battle, self.perfil, move, rng=FakeRng())
        battle.refresh_from_db()
        return acoes

    def test_proximo_da_equipe_entra_quando_o_primeiro_desmaia(self):
        battle = self._start()
        acoes = self._turn(battle, self.tackle)
        self.assertEqual(battle.status, 'active')
        self.assertEqual(battle.turn, 2)
        self.assertEqual(acoes[-1].kind, 'switch')
        self.assertIn('Rato1 desmaiou! Vai, Rato2!', acoes[-1].messages)

        ativos = battle.participants.filter(side=1, active=True)
        self.assertEqual([p.captured_pokemon for p in ativos], [self.fraco2])
        self.assertEqual(ativos[0].position, 2)
        self.fraco1.refresh_from_db()
        self.assertTrue(self.fraco1.desmaiado)   # fica de fora até o Centro Pokémon

    def test_perde_quando_a_equipe_inteira_desmaia(self):
        battle = self._start()
        self._turn(battle, self.tackle)
        self._turn(battle, self.tackle)
        self.assertEqual(battle.status, 'finished')
        self.assertEqual(battle.winner_side, 2)
        for pokemon in (self.fraco1, self.fraco2):
            pokemon.refresh_from_db()
            self.assertTrue(pokemon.desmaiado)
        # os dois ganham o XP menor de derrota; ninguém ganha moedas
        for participante in battle.participants.filter(side=1):
            self.assertGreater(participante.xp_gained, 0)
            self.assertEqual(participante.coins_gained, 0)

    def test_pula_quem_ja_esta_desmaiado(self):
        terceiro = self._pokemon(self.rattata, 2, self.tackle, apelido='Rato3')
        faint(self.fraco2)
        battle = self._start()
        acoes = self._turn(battle, self.tackle)
        self.assertIn('Rato1 desmaiou! Vai, Rato3!', acoes[-1].messages)
        self.assertEqual(battle.participants.get(side=1, active=True).captured_pokemon, terceiro)

    def test_reserva_forte_vence_e_ganha_as_moedas(self):
        forte = self._pokemon(self.squirtle, 100, self.water_gun, apelido='Forte')
        self.fraco2.posicao_equipe = None   # tira o Rato2: a ordem fica Rato1, Forte
        self.fraco2.save()
        battle = self._start()
        self._turn(battle, self.tackle)   # Rato1 desmaia, Forte entra
        for _ in range(5):
            self._turn(battle, self.water_gun)
            if battle.status != 'active':
                break
        self.assertEqual(battle.status, 'finished')
        self.assertEqual(battle.winner_side, 1)
        p_forte = battle.participants.get(captured_pokemon=forte)
        p_rato = battle.participants.get(captured_pokemon=self.fraco1)
        self.assertGreater(p_forte.coins_gained, 0)
        self.assertEqual(p_rato.coins_gained, 0)
        self.assertGreater(p_forte.xp_gained, p_rato.xp_gained)   # quem desmaiou ganha XP de derrota
        self.assertGreater(p_rato.xp_gained, 0)

    def test_nao_comeca_com_pokemon_desmaiado(self):
        faint(self.fraco1)
        with self.assertRaises(BattleError):
            self._start()

    def test_fugir_nao_cura(self):
        battle = self._start()
        self._turn(battle, self.tackle)
        flee(battle, self.perfil)
        self.fraco1.refresh_from_db()
        self.assertTrue(self.fraco1.desmaiado)


class TeamBattleViewTests(TeamBattleTests):
    # Os testes de serviço herdados não precisam rodar de novo aqui
    test_proximo_da_equipe_entra_quando_o_primeiro_desmaia = None
    test_perde_quando_a_equipe_inteira_desmaia = test_pula_quem_ja_esta_desmaiado = None
    test_reserva_forte_vence_e_ganha_as_moedas = test_nao_comeca_com_pokemon_desmaiado = None
    test_fugir_nao_cura = None

    def setUp(self):
        super().setUp()
        self.client.login(username='ash', password='x')

    def test_batalhar_comeca_com_o_primeiro_pronto(self):
        faint(self.fraco1)
        self.client.post(reverse('start_wild_battle'))
        battle = Battle.objects.get()
        self.assertEqual(battle.participants.get(side=1).captured_pokemon, self.fraco2)

    def test_equipe_toda_desmaiada_vai_para_o_centro(self):
        faint(self.fraco1)
        faint(self.fraco2)
        resposta = self.client.post(reverse('start_wild_battle'))
        self.assertRedirects(resposta, reverse('pokemon_center'))
        self.assertFalse(Battle.objects.exists())

    def test_equipe_vazia_vai_para_a_equipe(self):
        PokemonCapturado.objects.update(posicao_equipe=None)
        resposta = self.client.post(reverse('start_wild_battle'))
        self.assertRedirects(resposta, reverse('team'))

    def test_tela_mostra_a_troca(self):
        battle = self._start()
        self.client.post(reverse('battle_choose_move', args=[battle.pk]), {'move': self.tackle.pk})
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'Rato1 desmaiou! Vai, Rato2!')
        self.assertContains(pagina, '"kind": "switch"')
        self.assertContains(pagina, 'battle-bench__member--desmaiado')
        # o selvagem atacou o Rato1: a frase não pode chamar o Rato1 de selvagem
        self.assertContains(pagina, 'O selvagem charmander usou ember!')
        self.assertNotContains(pagina, 'O selvagem Rato1')

    def test_tela_de_derrota_mostra_o_xp_de_todos(self):
        battle = self._start()
        self._turn(battle, self.tackle)
        self._turn(battle, self.tackle)
        pagina = self.client.get(reverse('battle_detail', args=[battle.pk]))
        self.assertContains(pagina, 'Sua equipe inteira desmaiou')
        self.assertContains(pagina, 'Rato1 ganhou')
        self.assertContains(pagina, 'Rato2 ganhou')
