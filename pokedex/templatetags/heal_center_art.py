"""
Cena em pixel art do Centro (página /centro-pokemon/): sala, balcão, máquina de cura e a médica.

Uso no template:  {% load heal_center_art %} ... {% heal_center_scene %}

Arte original feita para este projeto (não copia sprite nem arte oficial). É um <svg> com
viewBox 192x108: 1 unidade = 1 "pixel" da arte. O CSS escala a cena inteira e o
shape-rendering="crispEdges" mantém os pixels duros.

Como editar:
- Sprites com muito detalhe (médica, coração da placa, planta, pokébola) são mapas de texto
  (SPRITE_*): cada letra vira um pixel com a classe de PALETA; '.' é transparente.
  Linhas de tamanhos diferentes são completadas com '.' à direita.
- Cada letra vira só uma CLASSE (hc-...). As cores ficam em static/css/heal-center.css,
  com variações para o modo escuro: aqui não tem nenhuma cor escrita.
- O resto (paredes, balcão, máquina) são retângulos com rect(x, y, largura, altura, classe).

⚠ Classes usadas pelo static/js/heal-center.js e pelo CSS: hc-nurse, hc-eye, hc-ball,
  data-slot (0 a 5), hc-screen-line, hc-sparkles, hc-machine. Mudou aqui, mude lá.
⚠ As 6 vagas da máquina (SLOTS) são as posições onde as pokébolas aparecem uma a uma.
⚠ Depois de mudar a arte NÃO precisa trocar o asset_v (o SVG sai no HTML), mas se mudar
  heal-center.css/js, troque o asset_v do templates/base.html.
"""
from functools import lru_cache

from django import template
from django.utils.safestring import mark_safe

register = template.Library()

W, H = 192, 108   # tamanho da arte em pixels

# letra do mapa -> classe CSS (cores em static/css/heal-center.css)
PALETA = {
    'k': 'hc-o',       # contorno
    'w': 'hc-w',       # branco (jaleco, brilho)
    'r': 'hc-r', 'R': 'hc-rd',          # vermelho / vermelho escuro
    'p': 'hc-blush', 'P': 'hc-mouth',   # bochecha / boca
    't': 'hc-band',    # faixa do cabelo (verde-água)
    'm': 'hc-scrub',   # roupa por baixo do jaleco
    's': 'hc-skin', 'S': 'hc-skin2',
    'h': 'hc-hair', 'H': 'hc-hair2',
    'y': 'hc-steth',   # estetoscópio
    'G': 'hc-metal',
    'e': 'hc-o hc-eye',   # olhos (piscam pelo CSS)
    'l': 'hc-leaf', 'L': 'hc-leaf2',
}

# Médica (24 x 28). Visual próprio: cabelo curto índigo com faixa verde-água e uma cruz
# branca, jaleco branco, estetoscópio amarelo, broche de coração. Da linha 27 para baixo
# fica escondida atrás do balcão.
SPRITE_MEDICA = [
    '........kkkkkkkk........',
    '......kkhhhhhhhhkk......',
    '.....khhhhhhhhhhhhk.....',
    '....khhhhhhHHhhhhhhk....',
    '....kttttttwwttttttk....',
    '...khttttwwwwwwtttthk...',
    '...khttttttwwtttttthk...',
    '...khhhhhhhhhhhhhhhhk...',
    '...khhhssssssssssHhhk...',
    '...khhssssssssssssHhk...',
    '...khhsseessssseesshk...',
    '...khhsseessssseesshk...',
    '...khhspssssssssspshk...',
    '...khhsssssPPssssshhk...',
    '...khhhSssssssssShhhk...',
    '...khhhhkSSSSSSkhhhhk...',
    '....khhhksssssskhhhk....',
    '..kwwwwwwkmssmkwwwwwwk..',
    '.kwwwwwwwkmmmmkwwwwwwwk.',
    'kwwwwwwwwykmmkywwwwwwwwk',
    'kwwwwwwwwywkkwywwwwwwwwk',
    'kwwwwwwwwwyGGywwwwwwwwwk',
    'kwwrrwwwwwwGGwwwwwwwwwwk',
    'kwwrrwwwwwwwwwwwwwwwwwwk',
    'kwkwwwwwwwwwwwwwwwwwwkwk',
    'ksskwwwwwwwwwwwwwwwwkssk',
    'ksskwwwwwwwwwwwwwwwwkssk',
    'kkkkkkkkkkkkkkkkkkkkkkkk',
]

# Coração com cruz (placa da parede), desenhado em escala 2.
SPRITE_CORACAO = [
    '.kkk...kkk.',
    'krrrk.krrrk',
    'krrrrkrrrrk',
    'krrrrwrrrrk',
    'krrrwwwrrrk',
    '.krrrwrrrk.',
    '..krrrrrk..',
    '...krrrk...',
    '....krk....',
    '.....k.....',
]

# Planta do canto (folhas; o vaso é feito com retângulos).
SPRITE_PLANTA = [
    '......lL........',
    '...L..lLl..l....',
    '..lll.lLl.lll...',
    '.llLll.l.llLl...',
    '.lLLLl.l.lLLll..',
    '..lLLlllllLLl...',
    '...llLLlLLll....',
    '..L..lLLLll..L..',
    '.lll..lLl...lll.',
    '.llLl.lLl..lLll.',
    '..lLLllLlllLLl..',
    '...llLLLLLLll...',
    '....llllllll....',
]

# Pokébola das vagas da máquina (5 x 5).
SPRITE_BOLA = [
    '.kkk.',
    'krrrk',
    'kkwkk',
    'kwwwk',
    '.kkk.',
]

# Canto de cima à esquerda de cada uma das 6 vagas da bandeja (2 fileiras de 3).
SLOTS = [(118, 48), (125, 48), (132, 48), (118, 54), (125, 54), (132, 54)]


def rect(x, y, w, h, cls):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" class="{cls}"/>'


def sprite(rows, x0, y0, scale=1):
    """Mapa de texto -> retângulos. Pixels iguais vizinhos na mesma linha viram um retângulo só."""
    largura = max(len(row) for row in rows)
    partes = []
    for dy, row in enumerate(rows):
        row = row.ljust(largura, '.')
        x = 0
        while x < largura:
            letra = row[x]
            fim = x
            while fim + 1 < largura and row[fim + 1] == letra:
                fim += 1
            if letra != '.':
                partes.append(rect(x0 + x * scale, y0 + dy * scale, (fim - x + 1) * scale, scale,
                                   PALETA[letra]))
            x = fim + 1
    return ''.join(partes)


def _sala():
    p = [
        rect(0, 0, W, 7, 'hc-ceil'), rect(0, 7, W, 1, 'hc-trim'),
        rect(0, 8, W, 44, 'hc-wall'),
        rect(0, 51, W, 1, 'hc-trim'), rect(0, 52, W, 18, 'hc-wall2'),
        rect(0, 70, W, 3, 'hc-base'),
        rect(0, 73, W, H - 73, 'hc-floor'),
    ]
    # frisos verticais da parede de baixo
    p += [rect(x, 52, 1, 18, 'hc-wall2-line') for x in range(6, W, 12)]
    # piso xadrez (8 x 8)
    for linha, y in enumerate(range(73, H, 8)):
        for coluna, x in enumerate(range(0, W, 8)):
            if (linha + coluna) % 2:
                p.append(rect(x, y, 8, min(8, H - y), 'hc-floor2'))
    return ''.join(p)


def _janela():
    p = [
        rect(10, 12, 5, 34, 'hc-curtain'), rect(12, 12, 1, 34, 'hc-curtain2'),   # cortina esquerda
        rect(14, 14, 30, 28, 'hc-o'), rect(16, 16, 26, 24, 'hc-sky'),
        # sol (claro) / lua (escuro): a cor muda pelo CSS
        rect(33, 19, 5, 3, 'hc-sun'), rect(34, 18, 3, 5, 'hc-sun'),
        # nuvens (somem no escuro) e estrelas (só no escuro)
        rect(18, 24, 8, 2, 'hc-cloud'), rect(20, 23, 4, 1, 'hc-cloud'),
        rect(31, 33, 9, 2, 'hc-cloud'), rect(33, 32, 4, 1, 'hc-cloud'),
        rect(19, 19, 1, 1, 'hc-star'), rect(24, 35, 1, 1, 'hc-star'), rect(39, 27, 1, 1, 'hc-star'),
        rect(22, 29, 1, 1, 'hc-star'), rect(36, 37, 1, 1, 'hc-star'),
        rect(28, 16, 2, 24, 'hc-frame'), rect(16, 27, 26, 2, 'hc-frame'),     # caixilho
        rect(43, 12, 5, 34, 'hc-curtain'), rect(45, 12, 1, 34, 'hc-curtain2'),  # cortina direita
        rect(9, 10, 40, 2, 'hc-wood'),     # varão
        rect(12, 42, 34, 3, 'hc-wood'),    # parapeito
    ]
    return ''.join(p)


def _planta():
    return (sprite(SPRITE_PLANTA, 16, 50)
            + rect(19, 62, 12, 3, 'hc-o') + rect(20, 63, 10, 1, 'hc-potrim')
            + rect(20, 65, 10, 9, 'hc-o') + rect(21, 65, 8, 8, 'hc-pot')
            + rect(21, 74, 8, 1, 'hc-shadow'))


def _placa():
    return (rect(82, 8, 28, 23, 'hc-o') + rect(83, 9, 26, 21, 'hc-plate')
            + sprite(SPRITE_CORACAO, 85, 10, scale=2))


def _quadro():
    """Mural da direita: uma tabela de cores (sem texto) presa com alfinetes."""
    p = [rect(150, 14, 28, 22, 'hc-o'), rect(151, 15, 26, 20, 'hc-board')]
    cores = ['hc-r', 'hc-band', 'hc-sun', 'hc-lamp', 'hc-leaf', 'hc-blush']
    for i in range(12):
        x = 154 + (i % 4) * 6
        y = 18 + (i // 4) * 5
        p.append(rect(x, y, 4, 3, cores[(i * 5) % len(cores)]))
    p += [rect(152, 15, 2, 2, 'hc-r'), rect(174, 15, 2, 2, 'hc-r')]
    return ''.join(p)


def _banco():
    return ''.join([
        rect(152, 52, 34, 9, 'hc-o'), rect(153, 53, 32, 7, 'hc-bench'),
        rect(150, 61, 38, 6, 'hc-o'), rect(151, 62, 36, 4, 'hc-bench2'),
        rect(153, 67, 3, 7, 'hc-o'), rect(182, 67, 3, 7, 'hc-o'),
        rect(151, 74, 36, 1, 'hc-shadow'),
    ])


def _luminarias():
    p = []
    for x in (60, 132):
        p += [
            # cone de luz (mais forte no modo escuro)
            f'<polygon class="hc-glow" points="{x - 4},16 {x + 7},16 {x + 26},73 {x - 23},73"/>',
            rect(x + 1, 7, 1, 4, 'hc-o'),
            rect(x - 4, 11, 11, 5, 'hc-o'), rect(x - 3, 12, 9, 3, 'hc-lamp'),
            rect(x - 1, 16, 5, 2, 'hc-bulb'),
        ]
    return ''.join(p)


def _maquina():
    """Máquina de cura em cima do balcão: monitor com batimento + bandeja de 6 vagas."""
    p = [
        rect(124, 39, 8, 7, 'hc-machdark'),                              # pescoço do monitor
        rect(118, 25, 20, 15, 'hc-o'), rect(119, 26, 18, 13, 'hc-screen'),
        # batimento (o CSS faz andar; no fim da cura pisca)
        '<g class="hc-screen-line">',
        rect(119, 33, 6, 1, 'hc-pulse'), rect(125, 30, 1, 4, 'hc-pulse'), rect(126, 33, 1, 4, 'hc-pulse'),
        rect(127, 33, 2, 1, 'hc-pulse'), rect(129, 31, 1, 3, 'hc-pulse'), rect(130, 33, 7, 1, 'hc-pulse'),
        '</g>',
        rect(120, 37, 2, 1, 'hc-led-g'), rect(123, 37, 2, 1, 'hc-led-r'),
        rect(114, 45, 28, 16, 'hc-o'), rect(115, 46, 26, 14, 'hc-mach'),   # corpo
        rect(115, 46, 26, 1, 'hc-w'),                                      # brilho de cima
        rect(117, 47, 22, 12, 'hc-machdark'),                              # bandeja
    ]
    p += [rect(x, y, 5, 5, 'hc-slot') for x, y in SLOTS]
    # luz da bandeja (acende durante a cura)
    p.append(rect(117, 47, 22, 12, 'hc-tray-light'))
    # pokébolas: escondidas até o JS colocar uma a uma (classe is-in)
    for i, (x, y) in enumerate(SLOTS):
        p.append(f'<g class="hc-ball" data-slot="{i}">{sprite(SPRITE_BOLA, x, y)}</g>')
    return '<g class="hc-machine">' + ''.join(p) + '</g>'


def _balcao():
    return ''.join([
        rect(42, 87, 110, 2, 'hc-shadow'),
        rect(40, 60, 112, 27, 'hc-o'),
        rect(41, 61, 110, 3, 'hc-ctop'), rect(41, 64, 110, 1, 'hc-o'),
        rect(41, 65, 110, 21, 'hc-cfront'),
        rect(41, 69, 110, 3, 'hc-cstripe'),
        rect(41, 81, 110, 5, 'hc-ckick'),
        # cruz branca num quadrado vermelho, no meio da frente
        rect(90, 72, 12, 9, 'hc-o'), rect(91, 73, 10, 7, 'hc-r'),
        rect(95, 74, 2, 5, 'hc-w'), rect(93, 75, 6, 3, 'hc-w'),
        # computador à esquerda
        rect(50, 47, 15, 12, 'hc-o'), rect(51, 48, 13, 9, 'hc-screen2'),
        rect(52, 49, 6, 1, 'hc-pulse'), rect(52, 51, 9, 1, 'hc-pulse'), rect(52, 53, 4, 1, 'hc-pulse'),
        rect(55, 59, 5, 2, 'hc-o'),
        # sininho do balcão
        rect(72, 58, 6, 3, 'hc-o'), rect(73, 58, 4, 2, 'hc-sun'), rect(74, 57, 2, 1, 'hc-o'),
    ])


def _brilhos():
    """Estrelinhas em volta da máquina no fim da cura (o CSS mostra com .is-done)."""
    p = []
    for x, y in ((111, 30), (143, 34), (113, 50), (144, 49), (128, 21)):
        p += [rect(x, y - 1, 1, 3, 'hc-spark'), rect(x - 1, y, 3, 1, 'hc-spark')]
    return '<g class="hc-sparkles">' + ''.join(p) + '</g>'


@lru_cache(maxsize=1)
def _svg():
    # Ordem = camadas: o que vem depois fica na frente. A médica vem antes do balcão
    # (as pernas ficam escondidas atrás dele); a máquina vem depois (fica em cima do balcão).
    partes = [
        _sala(), _janela(), _placa(), _quadro(), _luminarias(), _planta(), _banco(),
        '<g class="hc-nurse">', sprite(SPRITE_MEDICA, 84, 34), '</g>',
        _balcao(), _maquina(), _brilhos(),
    ]
    return (f'<svg class="heal-scene__art" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMid slice" '
            'shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg" role="img" '
            'aria-label="Centro de cura: a médica atrás do balcão, ao lado da máquina de cura">'
            + ''.join(partes) + '</svg>')


@register.simple_tag
def heal_center_scene():
    return mark_safe(_svg())   # ⚠ só texto fixo deste arquivo, nada vindo do usuário
