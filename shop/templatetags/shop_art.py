"""
Ícones em pixel art dos itens da loja (6 pokébolas + 6 pokelures, uma por raridade).

Uso no template:  {% load shop_art %} ... {% item_icon item.kind item.rarity %}
                  (opcional: {% item_icon item.kind item.rarity 'classe-extra' %})

Arte original feita para este projeto (não copia sprite oficial). Cada ícone é um <svg>
16 x 16: 1 unidade = 1 pixel da arte; o CSS escolhe o tamanho e o shape-rendering="crispEdges"
mantém os pixels duros. Mesmo esquema da cena do Centro (pokedex/templatetags/heal_center_art.py).

Como editar:
- Pokébola: todas usam a mesma BOLA (contorno, faixa, botão) e cada raridade tem um DESENHO por cima
  (só pinta onde a bola é tampa/fundo; contorno e botão nunca são cobertos).
- Pokelure: cada raridade tem o próprio frasco (LURE_*).
- Cada letra vira uma cor: COMUM (igual para todos) + a paleta da raridade (CORES_*).
  '.' é transparente. Linhas curtas são completadas com '.' à direita.
- As cores ficam escritas aqui (não no CSS) porque o item tem a mesma cor no claro e no escuro.

⚠ Classes usadas pelo static/css/shop.css: item-icon, item-icon--<kind>, item-icon--<raridade>,
  item-icon__smoke (fumaça que sobe, animada) e item-icon__sparkle (brilho que pisca).
⚠ Mudou a arte? NÃO precisa trocar o asset_v (o SVG sai no HTML). Mudou o shop.css? Troque.
"""
from functools import lru_cache

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

TAMANHO = 16

# Cores iguais em todos os ícones
COMUM = {
    'k': '#1d2430',   # contorno / faixa da bola
    'b': '#f4f6f0',   # botão da bola
    'W': '#f4f6f0',   # metade de baixo da bola
    'G': '#c3cad3',   # sombra da metade de baixo / fundo do vidro
    'w': '#ffffff',   # brilho
    'g': '#d7ecf3',   # vidro
    'c': '#b47c45',   # rolha
    'C': '#7a4f28',   # rolha (sombra)
    's': '#c9d3dc',   # fumaça (classe item-icon__smoke)
    'x': '#ffffff',   # brilho que pisca (classe item-icon__sparkle)
}

# Letras que ganham uma classe extra (animação no shop.css)
CLASSE_LETRA = {'s': 'item-icon__smoke', 'x': 'item-icon__sparkle'}

# Paleta por raridade. T/h/d = tampa da bola (cor, luz, sombra); L/l/D = líquido da pokelure;
# a/A = detalhe (desenho da bola, rótulo, estrela, ouro); F/f/y = chama da Lendária; 1-6 = arco-íris.
CORES = {
    'comum': {'T': '#e0483e', 'h': '#ff8a7a', 'd': '#a8281f',
              'L': '#e0483e', 'l': '#ff8a7a', 'D': '#a8281f'},
    'incomum': {'T': '#3fae6a', 'h': '#7fd99c', 'd': '#23784a', 'a': '#f4f7ee',
                'L': '#3fae6a', 'l': '#7fd99c', 'D': '#23784a'},
    'raro': {'T': '#3f86d0', 'h': '#86bdf0', 'd': '#245c9c', 'a': '#ffd84a',
             'L': '#3f86d0', 'l': '#86bdf0', 'D': '#245c9c'},
    'epico': {'T': '#8a52c8', 'h': '#b98ae8', 'd': '#5c3192', 'a': '#e6d0ff',
              'L': '#8a52c8', 'l': '#b98ae8', 'D': '#5c3192'},
    'lendario': {'T': '#f2b230', 'h': '#ffe08a', 'd': '#b97a12', 'a': '#e0482e', 'A': '#b97a12',
                 'W': '#fff3d6', 'G': '#e3c98e', 'o': '#f2c230', 'O': '#b97a12',   # o/O = ouro do incensário
                 'L': '#ff9a3c', 'l': '#ffd08a', 'D': '#c2560c',
                 'F': '#e0482e', 'f': '#ffa94d', 'y': '#ffe68a'},
    'mitico': {'T': '#ff6b6b', 'h': '#ffb3c8', 'd': '#c8457a', 'a': '#ff7ac8',
               '1': '#ff6b6b', '2': '#ffa94d', '3': '#ffd84a', '4': '#6ad48a', '5': '#5cb8f0',
               '6': '#a77cf0'},
}

# ---------- pokébolas ----------

# Bola base: T/h/d = tampa, k = contorno e faixa, b = botão, W/G = metade de baixo
BOLA = [
    '.....kkkkkk.....',
    '...kkTTTTTTkk...',
    '..kThhTTTTTTTk..',
    '.kThhTTTTTTTTdk.',
    '.kThTTTTTTTTTdk.',
    'kTTTTTkkkkTTTTdk',
    'kTTTTkbbbbkTTddk',
    'kkkkkkbwbbkkkkkk',
    'kkkkkkbbbbkkkkkk',
    'kWWWWkbbbbkWWGGk',
    'kWWWWWkkkkWWWWGk',
    '.kWWWWWWWWWWWGk.',
    '.kWWWWWWWWWWGGk.',
    '..kWWWWWWWWGGk..',
    '...kkGGGGGGkk...',
    '.....kkkkkk.....',
]
PINTAVEL = set('ThdWG')   # só essas letras da bola podem ser cobertas pelo desenho

# Desenho por cima da bola (cada raridade com o seu)
DESENHO_BOLA = {
    'comum': [],
    'incomum': [            # "V" claro na tampa
        '',
        '',
        '...aa......aa...',
        '....aa....aa....',
        '.....aa..aa.....',
    ],
    'raro': [               # estrela amarela no alto
        '',
        '.......aa.......',
        '......aaaa......',
        '....aaaaaaaa....',
        '......aaaa......',
        '.....a....a.....',
    ],
    'epico': [              # zigue-zague lilás
        '',
        '',
        '..a...a...a...a.',
        '.a.a.a.a.a.a.a..',
        'a...a...a...a...',
    ],
    'lendario': [           # chamas vermelhas subindo da faixa + base creme
        '',
        '',
        '...a....a....a..',
        '..aA...aAa..aA..',
        '.aAAa.aAAAa.aAa.',
        'aAAAAAAAAAAAAAAA',
        'AAAAAAAAAAAAAAAA',
    ],
    'mitico': [             # faixas de arco-íris + brilhos no fundo
        '',
        '1111111111111111',
        '2222222222222222',
        '3333333333333333',
        '4444444444444444',
        '5555555555555555',
        '6666666666666666',
        '',
        '',
        '',
        '..x.............',
        '............x...',
    ],
}

# ---------- pokelures (frascos de incenso) ----------

LURE = {
    'comum': [              # frasco redondo
        '.......s.s......',
        '......s...s.....',
        '.......s........',
        '......kkkk......',
        '......kcck......',
        '......kCCk......',
        '......kwgk......',
        '.....kkwgkk.....',
        '...kkgwggggkk...',
        '..kgwLLLLLLLgk..',
        '.kgwlLLLLLLLLgk.',
        '.kglLLLLLLLLDgk.',
        '.kgLLLLLLLLDDgk.',
        '..kgLLLLLLDDgk..',
        '...kkggggggkk...',
        '.....kkkkkk.....',
    ],
    'incomum': [            # garrafa alta com rótulo
        '.......s........',
        '........s.......',
        '.......s........',
        '......kkkk......',
        '......kcck......',
        '......kCCk......',
        '.....kkkkkk.....',
        '....kgwggggk....',
        '....kgwLLLLk....',
        '....kwlLLLDk....',
        '....kaaaaaak....',
        '....kwLLLLDk....',
        '....kglLLLDk....',
        '....kgLLLLDk....',
        '....kgDDDDDk....',
        '.....kkkkkk.....',
    ],
    'raro': [               # poção larga com estrela
        '........s.......',
        '.......s.s......',
        '........s.......',
        '......kkkk......',
        '......kcck......',
        '.....kkCCkk.....',
        '....kggggggk....',
        '...kgwggggggk...',
        '..kgwLLLLLLLLk..',
        '..kwLLLLaLLLDk..',
        '..kwLLLaaaLLDk..',
        '..klLaaaaaLLDk..',
        '..kLLLaaaLLLDk..',
        '..kLLaLLLaLLDk..',
        '..kDLLLLLLLDDk..',
        '...kkkkkkkkkk...',
    ],
    'epico': [              # frasco de cristal (losango)
        '.......s........',
        '........s...x...',
        '......kkkk......',
        '......kcck......',
        '......kCCk......',
        '......kwgk......',
        '.....kkwgkk.....',
        '.....kwlLLk.....',
        '....kwlLLLLk....',
        '...kwlLLLLLDk...',
        '..kwlLLLLLLDDk..',
        '...kLLLLLLDDk...',
        '....kLLLLDDk....',
        '.....kLLDDk..x..',
        '......kDDk......',
        '.......kk.......',
    ],
    'lendario': [           # incensário de ouro com chama
        '.......F........',
        '.......FF.......',
        '......FfFF......',
        '......FyfF......',
        '.....FFyyFF.....',
        '....kkkkkkkk....',
        '...kooOooOook...',
        '..kwooooooooOk..',
        '.kwoooLLLLoooOk.',
        '.koooLlLLLooOOk.',
        '..koooLLLLooOk..',
        '...kOooooooOk...',
        '....kkOOOOkk....',
        '.....koOOok.....',
        '....kooooOOk....',
        '....kkkkkkkk....',
    ],
    'mitico': [             # frasco prisma com gema e arco-íris
        '..x.........x...',
        '.......kk.......',
        '......kaak......',
        '.....kaaaak.....',
        '......kaak......',
        '......kwgk......',
        '.....kkwgkk.....',
        '....kgw1111k....',
        '...kgw111111k...',
        '..kw222222222k..',
        '..k3333333333k..',
        '..k4444444444k..',
        '..k5555555555k..',
        '...k66666666k...',
        '....kGGGGGGk....',
        '.....kkkkkkx....',
    ],
}

KINDS = ('pokebola', 'pokelure')


def _grade_bola(raridade):
    grade = [list(linha) for linha in BOLA]
    for y, linha in enumerate(DESENHO_BOLA.get(raridade, [])):
        for x, letra in enumerate(linha):
            if letra != '.' and grade[y][x] in PINTAVEL:
                grade[y][x] = letra
    return [''.join(linha) for linha in grade]


def _rects(linhas, paleta):
    """Mapa de texto -> retângulos. Pixels iguais vizinhos na mesma linha viram um retângulo só."""
    partes = []
    for y, linha in enumerate(linhas):
        linha = linha.ljust(TAMANHO, '.')
        x = 0
        while x < len(linha):
            letra = linha[x]
            fim = x
            while fim + 1 < len(linha) and linha[fim + 1] == letra:
                fim += 1
            if letra != '.':
                classe = CLASSE_LETRA.get(letra)
                extra = f' class="{classe}"' if classe else ''
                partes.append(f'<rect x="{x}" y="{y}" width="{fim - x + 1}" height="1" '
                              f'fill="{paleta[letra]}"{extra}/>')
            x = fim + 1
    return ''.join(partes)


@lru_cache(maxsize=None)
def _svg(kind, raridade):
    paleta = {**COMUM, **CORES[raridade]}
    linhas = _grade_bola(raridade) if kind == 'pokebola' else LURE[raridade]
    return (f'<svg class="item-icon item-icon--{kind} item-icon--{raridade}" viewBox="0 0 16 16" '
            'shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg" aria-hidden="true" '
            'focusable="false">' + _rects(linhas, paleta) + '</svg>')


@register.simple_tag
def item_icon(kind, rarity, extra_class=''):
    """SVG do item. Tipo/raridade desconhecidos caem no ícone comum (nunca quebra a página)."""
    kind = kind if kind in KINDS else 'pokebola'
    rarity = rarity if rarity in CORES else 'comum'
    svg = _svg(kind, rarity)   # ⚠ só texto fixo deste arquivo, nada vindo do usuário
    if extra_class:
        svg = svg.replace('class="item-icon ', f'class="item-icon {escape(extra_class)} ', 1)
    return mark_safe(svg)
