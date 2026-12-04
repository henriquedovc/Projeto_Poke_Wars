"""
Filtros de template para mostrar tipos de Pokémon (cor oficial e nome em português).

Uso nos templates: {% load pokemon_ui %} e então
  {{ especie.tipo_primario|tipo_pt }}   -> "Fogo"
  {{ especie.tipo_primario|tipo_cor }}  -> "#ee8130" (vai num style="--t1: ...")
  {% include 'pokedex/_type_chip.html' with tipo=especie.tipo_primario %}  -> chip colorido

⚠ As mesmas cores existem em static/css/battle.css (.battle-move--fire etc.). Se mudar uma
  cor aqui, mude lá também para a batalha continuar igual aos cards.
"""
from django import template

register = template.Library()

TIPO_CORES = {
    'normal': '#a8a77a', 'fire': '#ee8130', 'water': '#6390f0', 'electric': '#f7d02c',
    'grass': '#7ac74c', 'ice': '#96d9d6', 'fighting': '#c22e28', 'poison': '#a33ea1',
    'ground': '#e2bf65', 'flying': '#a98ff3', 'psychic': '#f95587', 'bug': '#a6b91a',
    'rock': '#b6a136', 'ghost': '#735797', 'dragon': '#6f35fc', 'dark': '#705746',
    'steel': '#b7b7ce', 'fairy': '#d685ad',
}

TIPO_PT = {
    'normal': 'Normal', 'fire': 'Fogo', 'water': 'Água', 'electric': 'Elétrico',
    'grass': 'Planta', 'ice': 'Gelo', 'fighting': 'Lutador', 'poison': 'Veneno',
    'ground': 'Terra', 'flying': 'Voador', 'psychic': 'Psíquico', 'bug': 'Inseto',
    'rock': 'Pedra', 'ghost': 'Fantasma', 'dragon': 'Dragão', 'dark': 'Sombrio',
    'steel': 'Aço', 'fairy': 'Fada',
}

# Tipos com cor clara: o chip usa texto escuro (texto branco ficaria ilegível).
TIPOS_CLAROS = {'normal', 'electric', 'ice', 'ground', 'steel', 'bug', 'rock'}

COR_PADRAO = '#a8a77a'   # tipo desconhecido (ex.: "shadow" da PokeAPI) usa a cor do Normal


@register.filter
def tipo_pt(tipo):
    """Nome do tipo em português; tipo desconhecido volta capitalizado."""
    tipo = (tipo or '').lower()
    return TIPO_PT.get(tipo, tipo.title())


@register.filter
def tipo_cor(tipo):
    """Cor oficial do tipo (hex). Só devolve valores da tabela, então é seguro num style=""."""
    return TIPO_CORES.get((tipo or '').lower(), COR_PADRAO)


@register.filter
def tipo_claro(tipo):
    """True se o chip do tipo precisa de texto escuro."""
    return (tipo or '').lower() in TIPOS_CLAROS


@register.filter
def nome_golpe(nome):
    """Nome do golpe da PokeAPI para exibir: 'fire-spin' -> 'fire spin' (o CSS capitaliza)."""
    return (nome or '').replace('-', ' ')
