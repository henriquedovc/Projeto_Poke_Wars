"""
Captura com pokébola durante a batalha selvagem (fase 3, PROJECT_CONTEXT seção 7.1).

Chance de captura:
    (capture_rate / 255) × bônus da pokébola × (1 − 2/3 × fração de HP que resta)
    - capture_rate vem da PokeAPI (0 a 255, maior = mais fácil), já importado pelo popular_pokedex
    - com HP cheio o fator de HP vale 1/3; quase sem HP, perto de 1
    - nunca menos que 1% e nunca mais que 100%
    - pokébola mítica (guaranteed_catch) captura sempre
"""
# ⚠ Fórmula aprovada no PROJECT_CONTEXT_POKE_WARS.md (7.1): se mudar, atualize o .md.
#   O bônus de cada pokébola fica no banco (Item.catch_bonus), não aqui.
MIN_CHANCE = 0.01


def catch_chance(capture_rate, ball, current_hp, max_hp):
    """Chance (0.0 a 1.0) de a pokébola `ball` (um shop.Item) capturar o selvagem."""
    if ball.guaranteed_catch:
        return 1.0
    hp_fraction = current_hp / max_hp if max_hp else 1
    bonus = float(ball.catch_bonus or 1)
    chance = (capture_rate / 255) * bonus * (1 - 2 / 3 * hp_fraction)
    return min(1.0, max(MIN_CHANCE, chance))


def chance_label(chance):
    """Texto curto da chance para a tela (ex.: '33%', '<1%' nunca aparece por causa do mínimo)."""
    percent = chance * 100
    if percent >= 10 or percent == int(percent):
        return f'{round(percent)}%'
    return f'{percent:.1f}%'.replace('.', ',')
