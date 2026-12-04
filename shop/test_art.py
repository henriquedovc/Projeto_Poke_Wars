"""Ícones em pixel art da loja (shop/templatetags/shop_art.py) e o nome novo do site."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .templatetags.shop_art import BOLA, CORES, COMUM, DESENHO_BOLA, LURE, TAMANHO, item_icon


class ItemIconTests(TestCase):
    def test_mapas_tem_16_colunas_e_letras_com_cor(self):
        # ⚠ Pega erro de digitação nos mapas: linha maior que 16 ou letra sem cor na paleta
        for raridade in CORES:
            paleta = {**COMUM, **CORES[raridade]}
            for nome, mapa in (('bola', BOLA), ('desenho', DESENHO_BOLA[raridade]), ('lure', LURE[raridade])):
                self.assertLessEqual(len(mapa), TAMANHO, (raridade, nome))
                for linha in mapa:
                    self.assertLessEqual(len(linha), TAMANHO, (raridade, nome, linha))
                    for letra in linha.replace('.', ''):
                        self.assertIn(letra, paleta, (raridade, nome, letra))

    def test_svg_de_cada_item(self):
        for kind in ('pokebola', 'pokelure'):
            for raridade in CORES:
                svg = item_icon(kind, raridade)
                self.assertIn(f'item-icon--{kind} item-icon--{raridade}', svg)
                self.assertIn('<rect', svg)

    def test_valor_desconhecido_cai_no_comum_e_classe_extra_escapada(self):
        self.assertIn('item-icon--pokebola item-icon--comum', item_icon('x', 'y'))
        self.assertIn('class="item-icon a&quot;b ', item_icon('pokebola', 'raro', 'a"b'))


class ShopPageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ash', password='senha-forte-123')
        self.client.force_login(self.user)

    def test_loja_mostra_icones_e_nome_novo(self):
        pagina = self.client.get(reverse('shop'))
        self.assertContains(pagina, 'item-icon--pokelure item-icon--mitico')
        self.assertContains(pagina, 'class="shop-card__tag"')
        self.assertContains(pagina, 'id="shop-pokelure"')
        self.assertContains(pagina, '<title>Loja • Poke Wars</title>', html=False)
        self.assertContains(pagina, '<span class="brand__main">WARS</span>', html=False)
