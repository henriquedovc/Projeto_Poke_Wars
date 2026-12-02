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

    def test_jogador_sem_pokemon_e_levado_para_captura(self):
        from django.contrib.auth.models import User
        User.objects.create_user('ash', password='x')
        self.client.login(username='ash', password='x')
        resposta = self.client.get('/')
        self.assertContains(resposta, 'Capturar o primeiro pokémon')
        self.assertNotContains(resposta, 'Criar conta')

    def test_pokedex_mudou_para_barra_pokedex(self):
        self.assertEqual(self.client.get('/pokedex/').status_code, 200)
