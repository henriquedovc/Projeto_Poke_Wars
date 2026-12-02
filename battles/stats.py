# ⚠ Fórmulas documentadas no PROJECT_CONTEXT_POKE_WARS.md (seção 4.4). Usadas na batalha, na ficha
#   do pokémon, na auto-seleção da equipe e na evolução: mudar aqui muda todos esses lugares.
def calculate_hp(base, iv, level):
    """HP real do pokemon naquele nível (fórmula oficial, sem EVs)."""
    return (2 * base + iv) * level // 100 + level + 10


def calculate_stat(base, iv, level):
    """Qualquer outro status (ataque, defesa, etc.) naquele nível (sem EVs e natureza)."""
    return (2 * base + iv) * level // 100 + 5