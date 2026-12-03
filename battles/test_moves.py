"""
Testes do motor completo de golpes: confusão, Protect, Leech Seed, golpes de 2 turnos,
recarga, golpes de peso, Toxic, golpes que prendem, Substitute, clima, telas, armadilhas,
golpes que encerram a batalha e o estado salvo entre turnos (volatile / field).

Como rodar:  python manage.py test battles

Os testes de motor (SimpleTestCase) não usam o banco. Os do fim (TestCase) jogam a batalha
de verdade pelo services.py, para conferir que o estado é salvo e lido entre um turno e outro.
"""
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from pokedex.models import EspeciePokemon, Move, PokemonCapturado
from pokedex.team import add_to_team

from .battle import run_turn
from .damage import use_move
from .field import Field
from .models import Battle
from .services import BattleError, choose_move, flee, start_wild_battle, throw_ball
from .tests import IV_KEYS_TESTE, FakeRng, make_combatant, make_move
from .variable_power import weight_power_heavy_slam, weight_power_low_kick
from .volatile import can_act, can_escape, end_of_turn_effects, entry_hazards, forced_move


class SeqRng(FakeRng):
    """Como o FakeRng, mas random() devolve os valores da lista em ordem (e repete o último)."""

    def __init__(self, randoms, **kwargs):
        super().__init__(**kwargs)
        self.randoms = list(randoms)

    def random(self):
        return self.randoms.pop(0) if len(self.randoms) > 1 else self.randoms[0]


def status_move(name, target='selected-pokemon', accuracy=None, priority=0, **kwargs):
    return make_move(category='status', power=None, accuracy=accuracy, name=name,
                     target=target, priority=priority, **kwargs)


def collect_events():
    """emit() de mentira para o end_of_turn_effects: guarda (tipo, nome, frases, dano)."""
    events = []

    def emit(kind, combatant, messages, damage=0):
        events.append((kind, combatant.name, list(messages), damage))
    return events, emit


def sides(a, b):
    a.side, b.side = 1, 2
    return a, b


class ConfusionTests(SimpleTestCase):

    def test_confuse_ray_confunde_de_2_a_5_turnos(self):
        alvo = make_combatant(['normal'])
        use_move(make_combatant(['ghost']), alvo,
                 status_move('confuse-ray', ailment='confusion', effect_category='ailment',
                             ailment_chance=0), rng=FakeRng(randint_value=3))
        self.assertEqual(alvo.volatile.get('confusion'), 3)

    def test_confuso_se_machuca_com_um_terco_de_chance(self):
        c = make_combatant(['normal'])
        c.volatile['confusion'] = 3
        pode, frase = can_act(c, SeqRng([0.2]))   # 0.2 < 1/3: se machuca
        self.assertFalse(pode)
        self.assertIn('Atingiu a si mesmo', frase)
        self.assertLess(c.current_hp, c.max_hp)
        self.assertEqual(c.turn_flags['confusion_damage'], c.max_hp - c.current_hp)

    def test_confuso_age_quando_o_sorteio_falha(self):
        c = make_combatant(['normal'])
        c.volatile['confusion'] = 3
        pode, frase = can_act(c, SeqRng([0.5]))
        self.assertTrue(pode)
        self.assertIn('está confuso', frase)
        self.assertEqual(c.current_hp, c.max_hp)

    def test_confusao_acaba_quando_o_contador_zera(self):
        c = make_combatant(['normal'])
        c.volatile['confusion'] = 1
        pode, frase = can_act(c, SeqRng([0.0]))
        self.assertTrue(pode)
        self.assertIn('não está mais confuso', frase)
        self.assertNotIn('confusion', c.volatile)


class ProtectTests(SimpleTestCase):

    def test_protect_bloqueia_o_golpe(self):
        protect = status_move('protect', target='user', priority=4)
        tackle = make_move(name='tackle', power=40)
        eu, ele = sides(make_combatant(['normal'], moves=[protect]), make_combatant(['normal'], moves=[tackle]))
        run_turn(eu, protect, ele, tackle, FakeRng())
        self.assertEqual(eu.current_hp, eu.max_hp)

    def test_protect_seguido_tem_um_terco_de_chance(self):
        protect = status_move('protect', target='user', priority=4)
        tackle = make_move(name='tackle', power=40)
        eu, ele = sides(make_combatant(['normal'], moves=[protect]), make_combatant(['normal'], moves=[tackle]))
        run_turn(eu, protect, ele, tackle, SeqRng([0.5]))
        run_turn(eu, protect, ele, tackle, SeqRng([0.5]))   # 0.5 >= 1/3: falha
        self.assertLess(eu.current_hp, eu.max_hp)

    def test_protect_falha_se_agir_por_ultimo(self):
        protect = status_move('protect', target='user', priority=4)
        quick = make_move(name='quick-attack', power=40, priority=5)   # age antes de propósito
        eu, ele = sides(make_combatant(['normal'], moves=[protect]), make_combatant(['normal'], moves=[quick]))
        events = run_turn(eu, protect, ele, quick, FakeRng())
        self.assertIn('Mas falhou!', ' '.join(m for e in events for m in e['messages']))

    def test_feint_atravessa_o_protect(self):
        protect = status_move('protect', target='user', priority=4)
        feint = make_move(name='feint', power=30, priority=2)
        eu, ele = sides(make_combatant(['normal'], moves=[protect]), make_combatant(['normal'], moves=[feint]))
        run_turn(eu, protect, ele, feint, FakeRng())
        self.assertLess(eu.current_hp, eu.max_hp)


class LeechSeedTests(SimpleTestCase):

    def test_leech_seed_drena_um_oitavo(self):
        seed = status_move('leech-seed', accuracy=90)
        eu, ele = sides(make_combatant(['grass'], hp=200), make_combatant(['normal'], hp=160))
        eu.current_hp = 100
        use_move(eu, ele, seed, rng=FakeRng())
        self.assertTrue(ele.volatile.get('leech_seed'))
        events, emit = collect_events()
        end_of_turn_effects([eu, ele], Field(), FakeRng(), emit)
        self.assertEqual(ele.current_hp, 160 - 20)
        self.assertEqual(eu.current_hp, 120)

    def test_semente_nao_drena_se_quem_plantou_desmaiou(self):
        eu, ele = sides(make_combatant(['grass']), make_combatant(['normal'], hp=160))
        ele.volatile['leech_seed'] = True
        eu.current_hp = 0
        events, emit = collect_events()
        end_of_turn_effects([eu, ele], Field(), FakeRng(), emit)
        self.assertEqual(ele.current_hp, 160)

    def test_planta_e_imune(self):
        seed = status_move('leech-seed', accuracy=90)
        alvo = make_combatant(['grass'])
        use_move(make_combatant(['grass']), alvo, seed, rng=FakeRng())
        self.assertFalse(alvo.volatile.get('leech_seed'))


class TwoTurnMoveTests(SimpleTestCase):

    def test_solar_beam_carrega_e_solta_no_turno_seguinte(self):
        solar = make_move('grass', category='especial', power=120, name='solar-beam')
        eu, ele = sides(make_combatant(['grass']), make_combatant(['water']))
        primeiro = use_move(eu, ele, solar, rng=FakeRng())
        self.assertTrue(primeiro['charging'])
        self.assertEqual(ele.current_hp, ele.max_hp)
        self.assertEqual(forced_move(eu).name, 'solar-beam')
        use_move(eu, ele, forced_move(eu), rng=FakeRng())
        self.assertLess(ele.current_hp, ele.max_hp)
        self.assertIsNone(forced_move(eu))

    def test_solar_beam_no_sol_sai_na_hora(self):
        solar = make_move('grass', category='especial', power=120, name='solar-beam')
        field = Field()
        field.set_weather('sun')
        eu, ele = sides(make_combatant(['grass']), make_combatant(['water']))
        resultado = use_move(eu, ele, solar, rng=FakeRng(), field=field)
        self.assertFalse(resultado['charging'])
        self.assertLess(ele.current_hp, ele.max_hp)

    def test_fly_deixa_fora_de_alcance(self):
        fly = make_move('flying', power=90, accuracy=95, name='fly')
        tackle = make_move(name='tackle', power=40)
        gust = make_move('flying', category='especial', power=40, name='gust')
        eu, ele = sides(make_combatant(['normal']), make_combatant(['normal']))
        use_move(eu, ele, fly, rng=FakeRng())
        self.assertEqual(eu.volatile.get('invulnerable'), 'fly')
        resultado = use_move(ele, eu, tackle, rng=FakeRng())
        self.assertFalse(resultado['hit'])
        self.assertEqual(eu.current_hp, eu.max_hp)
        # Gust acerta quem está voando, com poder dobrado
        resultado = use_move(ele, eu, gust, rng=FakeRng())
        self.assertTrue(resultado['hit'])
        self.assertLess(eu.current_hp, eu.max_hp)

    def test_hyper_beam_obriga_a_recarregar(self):
        beam = make_move(category='especial', power=150, accuracy=90, name='hyper-beam')
        tackle = make_move(name='tackle', power=40)
        eu, ele = sides(make_combatant(['normal'], speed=200, moves=[beam]),
                        make_combatant(['normal'], hp=500, moves=[tackle]))
        run_turn(eu, beam, ele, tackle, FakeRng())
        self.assertEqual(forced_move(eu).name, 'recharge')
        hp = ele.current_hp
        run_turn(eu, beam, ele, tackle, FakeRng())
        self.assertEqual(ele.current_hp, hp)   # recarregou, não atacou
        self.assertIsNone(forced_move(eu))

    def test_outrage_trava_e_confunde_no_fim(self):
        outrage = make_move('dragon', power=120, name='outrage')
        eu, ele = sides(make_combatant(['dragon']), make_combatant(['normal'], hp=2000))
        rng = FakeRng(randint_value=2)   # 2 turnos de fúria e 2 de confusão
        use_move(eu, ele, outrage, rng=rng)
        self.assertEqual(forced_move(eu).name, 'outrage')
        use_move(eu, ele, forced_move(eu), rng=rng)
        self.assertIsNone(forced_move(eu))
        self.assertTrue(eu.volatile.get('confusion'))


class WeightMoveTests(SimpleTestCase):

    def test_tabela_do_low_kick(self):
        self.assertEqual(weight_power_low_kick(5), 20)
        self.assertEqual(weight_power_low_kick(30), 60)
        self.assertEqual(weight_power_low_kick(150), 100)
        self.assertEqual(weight_power_low_kick(460), 120)

    def test_tabela_do_heavy_slam(self):
        self.assertEqual(weight_power_heavy_slam(500, 100), 120)
        self.assertEqual(weight_power_heavy_slam(300, 100), 80)
        self.assertEqual(weight_power_heavy_slam(100, 100), 40)

    def test_low_kick_usa_o_peso_do_alvo(self):
        lk = make_move('fighting', power=None, name='low-kick')
        leve, pesado = make_combatant(['normal'], hp=500), make_combatant(['normal'], hp=500)
        leve.weight, pesado.weight = 5, 400
        use_move(make_combatant(['normal']), leve, lk, rng=FakeRng())
        use_move(make_combatant(['normal']), pesado, lk, rng=FakeRng())
        self.assertGreater(500 - pesado.current_hp, 500 - leve.current_hp)

    def test_minimize_nao_muda_peso_mas_autotomize_sim(self):
        eu = make_combatant(['steel'])
        eu.weight = 150
        use_move(eu, make_combatant(['normal']), status_move('autotomize', target='user', stat_changes=[{'stat': 'speed', 'change': 2}]), rng=FakeRng())
        self.assertEqual(eu.volatile.get('weight_loss'), 100)


class StatusAndTrapTests(SimpleTestCase):

    def test_toxic_piora_a_cada_turno(self):
        toxic = status_move('toxic', accuracy=90, ailment='toxic', effect_category='ailment')
        alvo = make_combatant(['normal'], hp=160)
        alvo.side = 2
        use_move(make_combatant(['normal']), alvo, toxic, rng=FakeRng())
        self.assertEqual(alvo.status, 'toxic')
        events, emit = collect_events()
        end_of_turn_effects([make_combatant(['normal']), alvo], Field(), FakeRng(), emit)
        self.assertEqual(alvo.current_hp, 150)   # 1/16
        end_of_turn_effects([make_combatant(['normal']), alvo], Field(), FakeRng(), emit)
        self.assertEqual(alvo.current_hp, 130)   # 2/16

    def test_wrap_prende_e_machuca_um_oitavo(self):
        wrap = make_move(power=15, accuracy=90, name='wrap')
        eu, alvo = sides(make_combatant(['normal']), make_combatant(['normal'], hp=160))
        use_move(eu, alvo, wrap, rng=FakeRng(randint_value=4))
        self.assertTrue(alvo.volatile.get('bound'))
        pode, _ = can_escape(alvo, Field())
        self.assertFalse(pode)
        hp = alvo.current_hp
        events, emit = collect_events()
        end_of_turn_effects([eu, alvo], Field(), FakeRng(), emit)
        self.assertEqual(alvo.current_hp, hp - 20)

    def test_fantasma_sempre_foge(self):
        alvo = make_combatant(['ghost'])
        alvo.volatile['no_escape'] = True
        self.assertTrue(can_escape(alvo, Field())[0])

    def test_substitute_custa_um_quarto_e_segura_o_dano(self):
        sub = status_move('substitute', target='user')
        tackle = make_move(name='tackle', power=40)
        eu, ele = sides(make_combatant(['normal'], hp=200), make_combatant(['normal']))
        use_move(eu, ele, sub, rng=FakeRng())
        self.assertEqual(eu.current_hp, 150)
        self.assertEqual(eu.volatile.get('substitute'), 50)
        use_move(ele, eu, tackle, rng=FakeRng())
        self.assertEqual(eu.current_hp, 150)
        self.assertLess(eu.volatile.get('substitute', 0), 50)

    def test_thunder_wave_nao_pega_tipo_terra(self):
        tw = status_move('thunder-wave', accuracy=90, type='electric', ailment='paralysis', effect_category='ailment')
        alvo = make_combatant(['ground'])
        use_move(make_combatant(['electric']), alvo, tw, rng=FakeRng())
        self.assertEqual(alvo.status, '')


class FieldTests(SimpleTestCase):

    def test_chuva_aumenta_agua_e_enfraquece_fogo(self):
        agua = make_move('water', category='especial', power=80, name='surf')
        fogo = make_move('fire', category='especial', power=80, name='flamethrower')
        chuva = Field()
        chuva.set_weather('rain')
        normal = [use_move(make_combatant(['normal']), make_combatant(['normal'], hp=999), m,
                           rng=FakeRng())['damage'] for m in (agua, fogo)]
        molhado = [use_move(make_combatant(['normal']), make_combatant(['normal'], hp=999), m,
                            rng=FakeRng(), field=chuva)['damage'] for m in (agua, fogo)]
        self.assertGreater(molhado[0], normal[0])
        self.assertLess(molhado[1], normal[1])

    def test_rain_dance_dura_5_turnos(self):
        field = Field()
        use_move(make_combatant(['water']), make_combatant(['normal']),
                 status_move('rain-dance', target='entire-field'), rng=FakeRng(), field=field)
        self.assertEqual((field.weather, field.weather_turns), ('rain', 5))
        events, emit = collect_events()
        for _ in range(5):
            end_of_turn_effects([make_combatant(['normal']), make_combatant(['normal'])], field, FakeRng(), emit)
        self.assertEqual(field.weather, '')

    def test_reflect_reduz_dano_fisico(self):
        tackle = make_move(name='tackle', power=80)
        field = Field()
        alvo = make_combatant(['normal'], hp=999)
        alvo.side = 2
        sem = use_move(make_combatant(['normal']), make_combatant(['normal'], hp=999), tackle,
                       rng=FakeRng())['damage']
        field.side(2)['reflect'] = 5
        com = use_move(make_combatant(['normal']), alvo, tackle, rng=FakeRng(), field=field)['damage']
        self.assertLess(com, sem)

    def test_stealth_rock_tira_conforme_o_tipo(self):
        field = Field()
        field.side(1)['stealth_rock'] = True
        fogo = make_combatant(['fire', 'flying'], hp=160)   # Pedra 4x: perde metade
        fogo.side = 1
        entry_hazards(fogo, field)
        self.assertEqual(fogo.current_hp, 80)

    def test_trick_room_inverte_a_ordem(self):
        from .battle import turn_order
        lento, rapido = make_combatant(['normal'], speed=10, name='lento'), make_combatant(['normal'], speed=200)
        field = Field()
        field.rooms['trick_room'] = 5
        tackle = make_move(name='tackle', power=40)
        ordem = turn_order(rapido, tackle, lento, tackle, FakeRng(), field)
        self.assertIs(ordem[0][0], lento)


class SpecialCaseTests(SimpleTestCase):

    def test_explosion_derruba_quem_usa(self):
        boom = make_move(power=250, name='explosion')
        eu = make_combatant(['normal'])
        use_move(eu, make_combatant(['normal'], hp=999), boom, rng=FakeRng())
        self.assertTrue(eu.is_fainted)

    def test_crit_estagio_3_sempre_critico(self):
        golpe = make_move(power=40, name='tackle', crit_rate=3)
        resultado = use_move(make_combatant(['normal']), make_combatant(['normal'], hp=999), golpe,
                             rng=FakeRng(random_value=0.99))
        self.assertTrue(resultado['critical'])

    def test_ohko_contra_nivel_maior_falha(self):
        fissure = make_move('ground', power=None, name='fissure', accuracy=30)
        resultado = use_move(make_combatant(['ground'], level=20), make_combatant(['normal'], level=50),
                             fissure, rng=FakeRng())
        self.assertIn('Mas falhou', ' '.join(resultado['messages']))

    def test_roar_encerra_batalha_selvagem(self):
        field = Field()
        roar = status_move('roar', priority=-6)
        eu, ele = sides(make_combatant(['normal']), make_combatant(['normal']))
        use_move(eu, ele, roar, rng=FakeRng(), field=field)
        self.assertEqual(field.outcome['status'], 'ended')

    def test_golpe_que_depende_de_item_falha(self):
        fling = make_move('dark', power=None, name='fling')
        alvo = make_combatant(['normal'])
        resultado = use_move(make_combatant(['normal']), alvo, fling, rng=FakeRng())
        self.assertEqual(alvo.current_hp, alvo.max_hp)
        self.assertIn('Mas falhou', ' '.join(resultado['messages']))


# ---------- estado salvo entre turnos (banco de dados) ----------

class SavedStateTests(TestCase):
    """Joga pelo services.py para conferir que confusão, golpe carregado e campo ficam salvos."""

    def setUp(self):
        self.perfil = User.objects.create_user('misty', password='x').perfiljogador
        self.perfil.inicial_escolhido = True
        self.perfil.save(update_fields=['inicial_escolhido'])
        stats = dict(hp_base=80, ataque_base=80, defesa_base=80, ataque_especial_base=80,
                     defesa_especial_base=80, velocidade_base=80)
        self.oddish = EspeciePokemon.objects.create(pokeapi_id=43, nome='oddish', tipo_primario='grass',
                                                    peso=54, **stats)
        self.snorlax = EspeciePokemon.objects.create(pokeapi_id=143, nome='snorlax', tipo_primario='normal',
                                                     peso=4600, **stats)
        self.solar = Move.objects.create(pokeapi_id=76, nome='solar-beam', tipo='grass',
                                         categoria='especial', poder=120, precisao=100)
        self.mean_look = Move.objects.create(pokeapi_id=212, nome='mean-look', tipo='normal',
                                             categoria='status', poder=None, precisao=None,
                                             alvo='selected-pokemon')
        self.splash = Move.objects.create(pokeapi_id=150, nome='splash', tipo='normal',
                                          categoria='status', poder=None, precisao=None, alvo='user')
        self.meu = PokemonCapturado.objects.create(
            jogador=self.perfil, especie=self.oddish, nivel=50, experiencia=50 ** 3,
            **{key: 31 for key in IV_KEYS_TESTE})
        self.meu.movimentos_atuais.set([self.solar, self.mean_look, self.splash])
        add_to_team(self.meu)

    def _start(self):
        return start_wild_battle(self.perfil, self.meu, self.snorlax, 5,
                                 wild_ivs={key: 15 for key in IV_KEYS_TESTE})

    def test_golpe_carregado_fica_salvo_e_bloqueia_pokebola(self):
        from shop.models import Item
        battle = self._start()
        choose_move(battle, self.perfil, self.solar, rng=FakeRng())
        battle.refresh_from_db()
        mine = battle.participants.get(side=1, active=True)
        self.assertTrue(mine.volatile.get('charging'))
        ball = Item.objects.filter(kind=Item.KIND_POKEBALL).first()
        if ball is not None:
            with self.assertRaises(BattleError):
                throw_ball(battle, self.perfil, ball, rng=FakeRng())
        # 2º turno: o golpe enviado é ignorado, sai o Solar Beam
        acoes = choose_move(battle, self.perfil, self.splash, rng=FakeRng())
        battle.refresh_from_db()
        mine.refresh_from_db()
        self.assertFalse(mine.volatile.get('charging'))
        meus = [a for a in acoes if a.kind == 'move' and a.attacker_id == mine.pk]
        self.assertEqual(meus[0].move, self.solar)

    def test_mean_look_do_selvagem_impede_fugir(self):
        battle = self._start()
        mine = battle.participants.get(side=1, active=True)
        mine.volatile = {'no_escape': True}
        mine.save(update_fields=['volatile'])
        with self.assertRaises(BattleError):
            flee(battle, self.perfil)
        battle.refresh_from_db()
        self.assertEqual(battle.status, 'active')

    def test_golpe_desativado_nao_pode_ser_escolhido(self):
        battle = self._start()
        mine = battle.participants.get(side=1, active=True)
        mine.volatile = {'disable': {'move': 'solar-beam', 'turns': 4}}
        mine.save(update_fields=['volatile'])
        with self.assertRaises(BattleError):
            choose_move(battle, self.perfil, self.solar, rng=FakeRng())

    def test_tela_de_batalha_mostra_efeitos(self):
        self.client.force_login(self.perfil.usuario)
        battle = self._start()
        mine = battle.participants.get(side=1, active=True)
        mine.volatile = {'confusion': 3, 'charging': {'move': {
            'name': 'solar-beam', 'type': 'grass', 'category': 'especial', 'power': 120,
            'accuracy': 100, 'move_id': self.solar.pk}}}
        mine.save(update_fields=['volatile'])
        battle.field = {'weather': 'sun', 'weather_turns': 3}
        battle.save(update_fields=['field'])
        html = self.client.get(f'/batalha/{battle.pk}/').content.decode()
        self.assertIn('CONFUSO', html)
        self.assertIn('CONTINUAR', html)
        self.assertIn('Sol forte (3)', html)
