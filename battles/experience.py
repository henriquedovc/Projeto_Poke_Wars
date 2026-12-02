"""
Experiência (XP) e nível.

Regras (inspiradas nos jogos oficiais, simplificadas):
- Curva de nível "medium fast" para todas as espécies: para ESTAR no nível N,
  o pokemon precisa de N³ de XP total. Ex.: nível 10 = 1000 XP, nível 11 = 1331 XP.
- XP ganho ao derrotar um pokemon = XP base da espécie derrotada x nível dela / 7
  (fórmula das gerações 1 a 4).
- Quem perde também ganha um pouco (1/3), para o jogador não travar com um time
  fraco (regra decidida no PROJECT_CONTEXT, seção 7.1). Fugir não dá XP.
- Os atributos já são calculados pelo nível (battles/stats.py), então subir de
  nível já deixa o pokemon mais forte. Ao subir, ele também aprende os golpes novos.
- A evolução continua pausada de propósito (PROJECT_CONTEXT, seção 7.3).
"""
from pokedex.services import equipar_golpes_iniciais

# ⚠ Regras de XP documentadas no PROJECT_CONTEXT_POKE_WARS.md (changelog "XP/levels"): se mudar, atualize o .md.
MAX_LEVEL = 100
LOSER_XP_FRACTION = 1 / 3


def xp_for_level(level):
    """XP total necessário para estar nesse nível."""
    return level ** 3


def level_for_xp(xp):
    """Maior nível que esse XP total alcança (entre 1 e 100)."""
    level = 1
    while level < MAX_LEVEL and xp >= xp_for_level(level + 1):
        level += 1
    return level


def total_xp(captured_pokemon):
    """
    XP total do pokemon. Pokemons antigos (de antes do sistema de XP) ou com nível
    mudado à mão no admin podem ter XP menor que o do próprio nível: aí vale o do nível.
    """
    return max(captured_pokemon.experiencia, xp_for_level(captured_pokemon.nivel))


def base_experience(species):
    """
    XP base da espécie. Se o comando popular_experiencia ainda não rodou,
    usa uma estimativa: soma dos atributos base / 5 (dá valores parecidos com os oficiais).
    """
    if species.experiencia_base:
        return species.experiencia_base
    total_stats = (species.hp_base + species.ataque_base + species.defesa_base
                   + species.ataque_especial_base + species.defesa_especial_base
                   + species.velocidade_base)
    return max(1, round(total_stats / 5))


def battle_xp(defeated_species, defeated_level, won=True):
    """XP que o pokemon ganha pela batalha contra esse oponente."""
    xp = max(1, base_experience(defeated_species) * defeated_level // 7)
    if not won:
        xp = max(1, int(xp * LOSER_XP_FRACTION))
    return xp


def progress(captured_pokemon):
    """Dados para a barra de XP: quanto já tem no nível atual e quanto falta."""
    level = captured_pokemon.nivel
    xp = total_xp(captured_pokemon)
    if level >= MAX_LEVEL:
        return {'current': 0, 'needed': 0, 'percent': 100, 'to_next': 0, 'total': xp}
    start, end = xp_for_level(level), xp_for_level(level + 1)
    current = xp - start
    return {
        'current': current,
        'needed': end - start,
        'percent': round(current / (end - start) * 100),
        'to_next': end - xp,
        'total': xp,
    }


def grant_experience(captured_pokemon, amount):
    """
    Soma XP no pokemon e sobe de nível se der. Ao subir, aprende os golpes novos.
    Devolve (nível_antes, nível_depois).
    """
    level_before = captured_pokemon.nivel
    captured_pokemon.experiencia = total_xp(captured_pokemon) + amount
    captured_pokemon.nivel = max(level_before, level_for_xp(captured_pokemon.experiencia))
    captured_pokemon.save(update_fields=['experiencia', 'nivel'])
    if captured_pokemon.nivel > level_before:
        equipar_golpes_iniciais(captured_pokemon)
    return level_before, captured_pokemon.nivel
