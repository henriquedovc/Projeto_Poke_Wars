from django.test import SimpleTestCase, TestCase

# Create your tests here.


class ExtrairCryTests(SimpleTestCase):

    def test_prefere_o_cry_novo(self):
        from .pokeapi_client import extrair_cry
        dados = {'cries': {'latest': 'novo.ogg', 'legacy': 'antigo.ogg'}}
        self.assertEqual(extrair_cry(dados), 'novo.ogg')

    def test_usa_o_antigo_se_nao_tiver_novo(self):
        from .pokeapi_client import extrair_cry
        self.assertEqual(extrair_cry({'cries': {'latest': None, 'legacy': 'antigo.ogg'}}), 'antigo.ogg')

    def test_sem_cries(self):
        from .pokeapi_client import extrair_cry
        self.assertIsNone(extrair_cry({}))


class HomePageTests(TestCase):

    def test_visitante_ve_convite_para_criar_conta(self):
        resposta = self.client.get('/')
        self.assertContains(resposta, 'Criar conta')
        self.assertContains(resposta, 'Sua jornada')

    def test_jogador_novo_e_levado_para_o_inicial(self):
        from django.contrib.auth.models import User
        User.objects.create_user('ash', password='x')
        self.client.login(username='ash', password='x')
        resposta = self.client.get('/')
        self.assertContains(resposta, 'Escolher meu pokémon inicial')
        self.assertNotContains(resposta, 'Criar conta')

    def test_jogador_sem_pokemon_e_levado_para_captura(self):
        from django.contrib.auth.models import User
        perfil = User.objects.create_user('ash', password='x').perfiljogador
        perfil.inicial_escolhido = True   # já passou pela escolha do inicial (fase 2)
        perfil.save(update_fields=['inicial_escolhido'])
        self.client.login(username='ash', password='x')
        resposta = self.client.get('/')
        self.assertContains(resposta, 'Capturar o primeiro pokémon')
        self.assertNotContains(resposta, 'Criar conta')

    def test_pokedex_mudou_para_barra_pokedex(self):
        self.assertEqual(self.client.get('/pokedex/').status_code, 200)


# ---------- evolução ----------

from .models import EspecieMovimento, EspeciePokemon, Evolucao, Move, PokemonCapturado  # noqa: E402


def _no(species_id, detalhes=None, filhos=None):
    """Monta um nó de cadeia no formato da PokeAPI (/evolution-chain/)."""
    return {
        'species': {'name': f'sp{species_id}', 'url': f'https://pokeapi.co/api/v2/pokemon-species/{species_id}/'},
        'evolution_details': detalhes or [],
        'evolves_to': filhos or [],
    }


def _detalhe(gatilho, **extra):
    base = {'trigger': {'name': gatilho, 'url': ''}, 'min_level': None, 'item': None,
            'time_of_day': '', 'min_happiness': None, 'relative_physical_stats': None}
    base.update(extra)
    return base


class ExtrairEvolucoesTests(SimpleTestCase):

    def test_cadeia_por_nivel(self):
        from .pokeapi_client import extrair_evolucoes
        cadeia = {'chain': _no(1, filhos=[_no(2, [_detalhe('level-up', min_level=16)],
                                               [_no(3, [_detalhe('level-up', min_level=32)])])])}
        evolucoes = sorted(extrair_evolucoes(cadeia), key=lambda e: e['origem'])
        self.assertEqual([(e['origem'], e['destino'], e['nivel_minimo']) for e in evolucoes],
                         [(1, 2, 16), (2, 3, 32)])
        self.assertEqual(evolucoes[0]['condicoes'], {})

    def test_item_guarda_o_nome_do_item(self):
        from .pokeapi_client import extrair_evolucoes
        cadeia = {'chain': _no(133, filhos=[_no(134, [_detalhe('use-item', item={'name': 'water-stone', 'url': ''})])])}
        evolucao = extrair_evolucoes(cadeia)[0]
        self.assertEqual((evolucao['gatilho'], evolucao['item'], evolucao['nivel_minimo']),
                         ('use-item', 'water-stone', None))

    def test_amizade_vai_para_condicoes(self):
        from .pokeapi_client import extrair_evolucoes
        cadeia = {'chain': _no(172, filhos=[_no(25, [_detalhe('level-up', min_happiness=220)])])}
        evolucao = extrair_evolucoes(cadeia)[0]
        self.assertEqual(evolucao['condicoes'], {'min_happiness': 220})

    def test_varios_jeitos_prefere_item_a_local(self):
        from .pokeapi_client import extrair_evolucoes
        detalhes = [_detalhe('level-up', location={'name': 'mt-coronet', 'url': ''}),
                    _detalhe('use-item', item={'name': 'thunder-stone', 'url': ''})]
        cadeia = {'chain': _no(82, filhos=[_no(462, detalhes)])}
        evolucao = extrair_evolucoes(cadeia)[0]
        self.assertEqual(evolucao['gatilho'], 'use-item')
        self.assertEqual(evolucao['condicoes']['outros_gatilhos'], ['level-up'])


def _especie(pokeapi_id, nome, ataque=50, defesa=50):
    return EspeciePokemon.objects.create(
        pokeapi_id=pokeapi_id, nome=nome, tipo_primario='normal',
        hp_base=50, ataque_base=ataque, defesa_base=defesa,
        ataque_especial_base=50, defesa_especial_base=50, velocidade_base=50,
        sprite_url=f'https://exemplo.com/{pokeapi_id}.png',
    )


class EvolutionRulesTests(TestCase):

    def setUp(self):
        from django.contrib.auth.models import User
        self.perfil = User.objects.create_user('ash', password='x').perfiljogador
        self.perfil.inicial_escolhido = True   # já passou pela escolha do inicial (fase 2)
        self.perfil.save(update_fields=['inicial_escolhido'])
        self.bulbasaur = _especie(1, 'bulbasaur')
        self.ivysaur = _especie(2, 'ivysaur')
        self.venusaur = _especie(3, 'venusaur')
        Evolucao.objects.create(especie_origem=self.bulbasaur, especie_destino=self.ivysaur,
                                gatilho='level-up', nivel_minimo=16)
        Evolucao.objects.create(especie_origem=self.ivysaur, especie_destino=self.venusaur,
                                gatilho='level-up', nivel_minimo=32)

    def _captura(self, especie, nivel, apelido=None, iv_ataque=20, iv_defesa=20):
        return PokemonCapturado.objects.create(
            jogador=self.perfil, especie=especie, nivel=nivel, experiencia=nivel ** 3, apelido=apelido,
            iv_hp=7, iv_ataque=iv_ataque, iv_defesa=iv_defesa,
            iv_ataque_especial=8, iv_defesa_especial=9, iv_velocidade=10,
        )

    def test_nao_evolui_antes_do_nivel(self):
        from .evolution import evoluir
        captura = self._captura(self.bulbasaur, 15)
        self.assertEqual(evoluir(captura), [])
        captura.refresh_from_db()
        self.assertEqual(captura.especie, self.bulbasaur)

    def test_evolui_no_nivel_e_mantem_ivs_xp_e_apelido(self):
        from .evolution import evoluir
        captura = self._captura(self.bulbasaur, 16, apelido='Folhinha')
        passos = evoluir(captura)
        captura.refresh_from_db()
        self.assertEqual(captura.especie, self.ivysaur)
        self.assertEqual(captura.evolucoes, 1)
        self.assertEqual((captura.nivel, captura.experiencia, captura.apelido), (16, 16 ** 3, 'Folhinha'))
        self.assertEqual((captura.iv_hp, captura.iv_ataque, captura.iv_velocidade), (7, 20, 10))
        self.assertEqual(passos[0]['de']['nome'], 'bulbasaur')
        self.assertEqual(passos[0]['para']['nome'], 'ivysaur')

    def test_pula_dois_estagios_se_ja_tiver_nivel(self):
        from .evolution import evoluir
        captura = self._captura(self.bulbasaur, 40)
        passos = evoluir(captura)
        self.assertEqual([p['para']['nome'] for p in passos], ['ivysaur', 'venusaur'])
        captura.refresh_from_db()
        self.assertEqual((captura.especie, captura.evolucoes), (self.venusaur, 2))

    def test_atributos_sobem_com_a_especie_nova(self):
        from battles.combatant import combatant_from_captured
        from .evolution import evoluir
        self.ivysaur.ataque_base = 62
        self.ivysaur.save()
        captura = self._captura(self.bulbasaur, 16)
        antes = combatant_from_captured(captura).attack
        evoluir(captura)
        self.assertGreater(combatant_from_captured(captura).attack, antes)

    def test_aprende_golpe_da_especie_nova(self):
        from .evolution import evoluir
        tackle = Move.objects.create(pokeapi_id=33, nome='tackle', tipo='normal', categoria='fisico', poder=40)
        razor = Move.objects.create(pokeapi_id=75, nome='razor-leaf', tipo='grass', categoria='fisico', poder=55)
        EspecieMovimento.objects.create(especie=self.bulbasaur, movimento=tackle, nivel_aprendizado=1)
        EspecieMovimento.objects.create(especie=self.ivysaur, movimento=tackle, nivel_aprendizado=1)
        EspecieMovimento.objects.create(especie=self.ivysaur, movimento=razor, nivel_aprendizado=16)
        captura = self._captura(self.bulbasaur, 16)
        captura.movimentos_atuais.set([tackle])
        passos = evoluir(captura)
        self.assertEqual(passos[0]['golpes_novos'], ['razor-leaf'])
        self.assertIn(razor, captura.movimentos_atuais.all())

    def test_evolucao_por_item_vira_nivel_alternativo(self):
        from .evolution import NIVEL_EVOLUCAO_ALTERNATIVA, evoluir, nivel_para_evoluir
        eevee, vaporeon = _especie(133, 'eevee'), _especie(134, 'vaporeon')
        evolucao = Evolucao.objects.create(especie_origem=eevee, especie_destino=vaporeon,
                                           gatilho='use-item', item='water-stone')
        self.assertEqual(nivel_para_evoluir(evolucao), NIVEL_EVOLUCAO_ALTERNATIVA)
        self.assertEqual(evoluir(self._captura(eevee, NIVEL_EVOLUCAO_ALTERNATIVA - 1)), [])
        passos = evoluir(self._captura(eevee, NIVEL_EVOLUCAO_ALTERNATIVA))
        self.assertEqual(passos[0]['para']['nome'], 'vaporeon')

    def test_alternativa_vem_depois_da_evolucao_anterior(self):
        from .evolution import nivel_para_evoluir
        gastly, haunter, gengar = _especie(92, 'gastly'), _especie(93, 'haunter'), _especie(94, 'gengar')
        Evolucao.objects.create(especie_origem=gastly, especie_destino=haunter, gatilho='level-up', nivel_minimo=25)
        troca = Evolucao.objects.create(especie_origem=haunter, especie_destino=gengar, gatilho='trade')
        self.assertEqual(nivel_para_evoluir(troca), 35)

    def test_alternativa_nao_fura_a_fila_da_evolucao_por_nivel(self):
        from .evolution import nivel_para_evoluir
        slowpoke, slowbro, slowking = _especie(79, 'slowpoke'), _especie(80, 'slowbro'), _especie(199, 'slowking')
        Evolucao.objects.create(especie_origem=slowpoke, especie_destino=slowbro, gatilho='level-up', nivel_minimo=37)
        troca = Evolucao.objects.create(especie_origem=slowpoke, especie_destino=slowking, gatilho='trade')
        self.assertEqual(nivel_para_evoluir(troca), 37)

    def test_shedinja_e_ignorado(self):
        from .evolution import evolucoes_possiveis
        nincada, shedinja = _especie(290, 'nincada'), _especie(292, 'shedinja')
        Evolucao.objects.create(especie_origem=nincada, especie_destino=shedinja, gatilho='shed')
        self.assertEqual(evolucoes_possiveis(nincada), [])

    def test_tyrogue_depende_de_ataque_e_defesa(self):
        from .evolution import proxima_evolucao
        tyrogue = _especie(236, 'tyrogue')
        lee, chan = _especie(106, 'hitmonlee'), _especie(107, 'hitmonchan')
        Evolucao.objects.create(especie_origem=tyrogue, especie_destino=lee, gatilho='level-up',
                                nivel_minimo=20, condicoes={'relative_physical_stats': 1})
        Evolucao.objects.create(especie_origem=tyrogue, especie_destino=chan, gatilho='level-up',
                                nivel_minimo=20, condicoes={'relative_physical_stats': -1})
        forte = self._captura(tyrogue, 20, iv_ataque=31, iv_defesa=0)
        defensivo = self._captura(tyrogue, 20, iv_ataque=0, iv_defesa=31)
        self.assertEqual(proxima_evolucao(forte).especie_destino, lee)
        self.assertEqual(proxima_evolucao(defensivo).especie_destino, chan)

    def test_varias_opcoes_escolha_fixa_por_pokemon(self):
        from .evolution import proxima_evolucao
        eevee = _especie(133, 'eevee')
        for pokeapi_id, nome, item in ((134, 'vaporeon', 'water-stone'), (135, 'jolteon', 'thunder-stone')):
            Evolucao.objects.create(especie_origem=eevee, especie_destino=_especie(pokeapi_id, nome),
                                    gatilho='use-item', item=item)
        capturas = [self._captura(eevee, 30) for _ in range(4)]
        destinos = {proxima_evolucao(c).especie_destino.nome for c in capturas}
        self.assertEqual(destinos, {'vaporeon', 'jolteon'})   # pokemons diferentes, formas diferentes
        self.assertEqual(proxima_evolucao(capturas[0]), proxima_evolucao(capturas[0]))   # e sempre a mesma


class EvolutionViewTests(EvolutionRulesTests):
    """Ficha do pokémon: próxima evolução, botão EVOLUIR e o momento da evolução."""

    # os testes de regra não precisam rodar de novo aqui
    test_nao_evolui_antes_do_nivel = test_evolui_no_nivel_e_mantem_ivs_xp_e_apelido = None
    test_pula_dois_estagios_se_ja_tiver_nivel = test_atributos_sobem_com_a_especie_nova = None
    test_aprende_golpe_da_especie_nova = test_evolucao_por_item_vira_nivel_alternativo = None
    test_alternativa_vem_depois_da_evolucao_anterior = None
    test_alternativa_nao_fura_a_fila_da_evolucao_por_nivel = test_shedinja_e_ignorado = None
    test_tyrogue_depende_de_ataque_e_defesa = test_varias_opcoes_escolha_fixa_por_pokemon = None

    def setUp(self):
        super().setUp()
        self.client.login(username='ash', password='x')

    def test_ficha_mostra_proxima_evolucao(self):
        from django.urls import reverse
        captura = self._captura(self.bulbasaur, 10)
        pagina = self.client.get(reverse('pokemon_detail', args=[captura.pk]))
        self.assertContains(pagina, 'PRÓXIMA EVOLUÇÃO')
        self.assertContains(pagina, 'faltam 6 níveis')
        self.assertNotContains(pagina, 'EVOLUIR</button>')

    def test_botao_evoluir_mostra_o_momento_uma_vez(self):
        from django.urls import reverse
        captura = self._captura(self.bulbasaur, 20)
        pagina = self.client.get(reverse('pokemon_detail', args=[captura.pk]))
        self.assertContains(pagina, 'EVOLUIR</button>')
        resposta = self.client.post(reverse('evolve_pokemon', args=[captura.pk]), follow=True)
        self.assertContains(resposta, 'id="evolution-data"')
        captura.refresh_from_db()
        self.assertEqual(captura.especie, self.ivysaur)
        de_novo = self.client.get(reverse('pokemon_detail', args=[captura.pk]))
        self.assertNotContains(de_novo, 'id="evolution-data"')

    def test_nao_evolui_pokemon_de_outro_jogador(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        captura = self._captura(self.bulbasaur, 20)
        gary = User.objects.create_user('gary', password='x').perfiljogador
        gary.inicial_escolhido = True
        gary.save(update_fields=['inicial_escolhido'])
        self.client.logout()
        self.client.login(username='gary', password='x')
        resposta = self.client.post(reverse('evolve_pokemon', args=[captura.pk]))
        self.assertEqual(resposta.status_code, 404)
        captura.refresh_from_db()
        self.assertEqual(captura.especie, self.bulbasaur)


# ---------- pokémon inicial (fase 2) ----------

class StarterTests(TestCase):
    """Escolha obrigatória e única do pokémon inicial (pokedex/starter.py)."""

    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_user('ash', password='x')
        self.perfil = self.user.perfiljogador
        self.charmander = _especie(4, 'charmander')
        self.totodile = _especie(158, 'totodile')
        self.pidgey = _especie(16, 'pidgey')   # não é inicial
        self.scratch = Move.objects.create(pokeapi_id=10, nome='scratch', tipo='normal',
                                           categoria='fisico', poder=40, precisao=100)
        EspecieMovimento.objects.create(especie=self.charmander, movimento=self.scratch, nivel_aprendizado=1)
        self.client.login(username='ash', password='x')

    def test_jogador_novo_comeca_sem_pokemon_e_sem_inicial(self):
        self.assertFalse(self.perfil.inicial_escolhido)
        self.assertEqual(self.perfil.pokemons.count(), 0)

    def test_escolher_cria_inicial_com_ivs_bons(self):
        from .starter import STARTER_IV_RANGE, STARTER_LEVEL, choose_starter
        pokemon = choose_starter(self.perfil, self.charmander)
        self.assertEqual(pokemon.nivel, STARTER_LEVEL)
        self.assertEqual(pokemon.experiencia, STARTER_LEVEL ** 3)
        for campo in ('iv_hp', 'iv_ataque', 'iv_defesa', 'iv_ataque_especial',
                      'iv_defesa_especial', 'iv_velocidade'):
            self.assertTrue(STARTER_IV_RANGE[0] <= getattr(pokemon, campo) <= STARTER_IV_RANGE[1])
        self.assertIn(self.scratch, pokemon.movimentos_atuais.all())
        self.perfil.refresh_from_db()
        self.assertTrue(self.perfil.inicial_escolhido)

    def test_so_escolhe_uma_vez(self):
        from .starter import StarterError, choose_starter
        choose_starter(self.perfil, self.charmander)
        with self.assertRaises(StarterError):
            choose_starter(self.perfil, self.totodile)
        self.assertEqual(self.perfil.pokemons.count(), 1)

    def test_so_aceita_iniciais(self):
        from .starter import StarterError, choose_starter
        with self.assertRaises(StarterError):
            choose_starter(self.perfil, self.pidgey)
        self.assertEqual(self.perfil.pokemons.count(), 0)

    def test_paginas_de_jogo_levam_para_a_escolha(self):
        from django.urls import reverse
        for nome in ('gacha', 'my_pokemons', 'shop', 'battle_home'):
            resposta = self.client.get(reverse(nome))
            self.assertRedirects(resposta, reverse('choose_starter'), msg_prefix=nome)

    def test_paginas_livres_continuam_abertas(self):
        from django.urls import reverse
        for nome in ('home', 'pokedex_list', 'choose_starter'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 200, nome)

    def test_tela_lista_iniciais_por_regiao(self):
        from django.urls import reverse
        resposta = self.client.get(reverse('choose_starter'))
        self.assertContains(resposta, 'Kanto')
        self.assertContains(resposta, 'Johto')
        self.assertContains(resposta, 'charmander')
        self.assertNotContains(resposta, 'pidgey')
        self.assertContains(resposta, 'Escolher inicial')   # link no menu

    def test_escolher_pela_tela(self):
        from django.urls import reverse
        resposta = self.client.post(reverse('choose_starter'), {'especie': self.charmander.pk})
        pokemon = self.perfil.pokemons.get()
        self.assertRedirects(resposta, reverse('pokemon_detail', args=[pokemon.pk]))
        self.assertEqual(self.client.get(reverse('my_pokemons')).status_code, 200)   # liberado
        # voltar à escolha depois leva para o time
        self.assertRedirects(self.client.get(reverse('choose_starter')), reverse('my_pokemons'))

    def test_confirmar_sem_escolher_mostra_erro(self):
        from django.urls import reverse
        resposta = self.client.post(reverse('choose_starter'), {}, follow=True)
        self.assertContains(resposta, 'Escolha um dos pokémon antes de confirmar.')
        self.assertEqual(self.perfil.pokemons.count(), 0)

    def test_cadastro_leva_para_o_inicial(self):
        from django.urls import reverse
        self.client.logout()
        resposta = self.client.post(reverse('register'), {
            'username': 'misty', 'password1': 'S3nha-forte-123', 'password2': 'S3nha-forte-123',
        })
        self.assertRedirects(resposta, reverse('choose_starter'))

    def test_migracao_marca_quem_ja_tinha_pokemon(self):
        from importlib import import_module
        from django.apps import apps
        migracao = import_module('jogadores.migrations.0003_perfiljogador_inicial_escolhido')
        PokemonCapturado.objects.create(jogador=self.perfil, especie=self.pidgey, nivel=5)
        from django.contrib.auth.models import User
        sem_pokemon = User.objects.create_user('brock', password='x').perfiljogador
        migracao.marcar_quem_ja_tem_pokemon(apps, None)
        self.perfil.refresh_from_db()
        sem_pokemon.refresh_from_db()
        self.assertTrue(self.perfil.inicial_escolhido)
        self.assertFalse(sem_pokemon.inicial_escolhido)
