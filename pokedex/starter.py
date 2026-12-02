"""
Pokémon inicial (fase 2 do novo ciclo de jogo, PROJECT_CONTEXT seção 7.1).

Regras:
- Jogador novo começa sem pokémon e precisa escolher um inicial antes de jogar.
- Escolha única, entre os iniciais de QUALQUER região (os 3 clássicos de cada geração).
- O inicial chega no nível 5 com IVs bons garantidos: cada IV é sorteado entre 21 e 31
  (toda estatística fica pelo menos "rara" na escala de IV de pokedex/gacha.py).
- Quem já tinha pokémon antes desta fase não escolhe (migração jogadores/0003).
"""
import random

from django.db import transaction

from battles.experience import xp_for_level
from jogadores.models import PerfilJogador

from .gacha import calcular_raridade_geral
from .models import EspeciePokemon, PokemonCapturado
from .services import equipar_golpes_iniciais
from .team import add_to_team

# ⚠ Valores aprovados no PROJECT_CONTEXT_POKE_WARS.md (fase 2 no changelog): se mudar, atualize o .md.
STARTER_LEVEL = 5
STARTER_IV_RANGE = (21, 31)

# (região, geração, pokeapi_ids na ordem planta / fogo / água)
STARTER_REGIONS = [
    ('Kanto', 1, (1, 4, 7)),
    ('Johto', 2, (152, 155, 158)),
    ('Hoenn', 3, (252, 255, 258)),
    ('Sinnoh', 4, (387, 390, 393)),
    ('Unova', 5, (495, 498, 501)),
    ('Kalos', 6, (650, 653, 656)),
    ('Alola', 7, (722, 725, 728)),
    ('Galar', 8, (810, 813, 816)),
    ('Paldea', 9, (906, 909, 912)),
]
STARTER_IDS = {pokeapi_id for _, _, ids in STARTER_REGIONS for pokeapi_id in ids}

# ⚠ Mesma lista em shop/lures.py e battles/services.py (nomes dos campos de IV): mude nos três.
IV_KEYS = ('iv_hp', 'iv_ataque', 'iv_defesa',
           'iv_ataque_especial', 'iv_defesa_especial', 'iv_velocidade')


class StarterError(Exception):
    """Erro de regra da escolha do inicial. A view mostra a mensagem."""


def needs_starter(perfil):
    return not perfil.inicial_escolhido


def starter_regions():
    """Regiões com as espécies iniciais que existem no banco (sem a espécie, ela não aparece)."""
    species = {s.pokeapi_id: s for s in EspeciePokemon.objects.filter(pokeapi_id__in=STARTER_IDS)}
    regions = []
    for name, generation, ids in STARTER_REGIONS:
        found = [species[i] for i in ids if i in species]
        if found:
            regions.append({'name': name, 'generation': generation, 'species': found})
    return regions


def roll_starter_ivs(rng=random):
    low, high = STARTER_IV_RANGE
    return {key: rng.randint(low, high) for key in IV_KEYS}


def choose_starter(perfil, especie, rng=random):
    """Cria o inicial do jogador e marca que ele já escolheu. Só funciona uma vez."""
    if especie.pokeapi_id not in STARTER_IDS:
        raise StarterError('Esse pokémon não é um inicial.')
    with transaction.atomic():
        # trava o perfil: dois cliques ao mesmo tempo não criam dois iniciais
        perfil_travado = PerfilJogador.objects.select_for_update().get(pk=perfil.pk)
        if perfil_travado.inicial_escolhido:
            raise StarterError('Você já escolheu seu pokémon inicial.')
        pokemon = PokemonCapturado.objects.create(
            jogador=perfil_travado, especie=especie,
            nivel=STARTER_LEVEL, experiencia=xp_for_level(STARTER_LEVEL),
            **roll_starter_ivs(rng),
        )
        equipar_golpes_iniciais(pokemon)
        add_to_team(pokemon)   # o inicial é o primeiro da equipe
        perfil_travado.inicial_escolhido = True
        perfil_travado.save(update_fields=['inicial_escolhido'])
    perfil.inicial_escolhido = True
    pokemon.raridade_iv_geral = calcular_raridade_geral({k: getattr(pokemon, k) for k in IV_KEYS})
    return pokemon
