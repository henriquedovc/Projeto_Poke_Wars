"""
Peças pequenas usadas por vários arquivos do motor (damage.py, volatile.py, status_moves.py):
estágios de atributo, cura, condições (paralisia, queimadura...), confusão e quem "está no chão".

Regras oficiais (geração 9), simplificadas onde o jogo não tem o sistema (habilidades, itens):
- Estágios de -6 a +6: +1 = x1,5; +2 = x2; -1 = x0,67... Precisão/evasão: +1 = x1,33.
- Uma condição principal por vez: paralisia, queimadura, veneno, veneno grave (Toxic), sono, congelamento.
- Imunidades: Fogo não queima, Elétrico não paralisa, Venenoso e Aço não envenenam, Gelo não congela.
- Safeguard (lado de quem sofre) impede condição e confusão causadas pelo OPONENTE.
- Terreno nebuloso impede condição e confusão em quem está no chão; terreno elétrico impede sono.
- Sol forte impede congelamento. Uproar impede sono.
- Mist (lado de quem sofre) impede quedas de atributo causadas pelo oponente.
"""
STAT_ATTRS = {
    'attack': 'attack', 'defense': 'defense', 'special-attack': 'sp_attack',
    'special-defense': 'sp_defense', 'speed': 'speed',
}
STAT_LABELS = {
    'attack': 'o ataque', 'defense': 'a defesa', 'special-attack': 'o ataque especial',
    'special-defense': 'a defesa especial', 'speed': 'a velocidade',
    'accuracy': 'a precisão', 'evasion': 'a evasão',
}
STATUS_INFLICTED = {
    'paralysis': 'foi paralisado', 'burn': 'foi queimado', 'poison': 'foi envenenado',
    'toxic': 'foi gravemente envenenado', 'sleep': 'adormeceu', 'freeze': 'foi congelado',
}
STATUS_IMMUNE_TYPES = {
    'paralysis': {'electric'}, 'burn': {'fire'}, 'poison': {'poison', 'steel'},
    'toxic': {'poison', 'steel'}, 'freeze': {'ice'}, 'sleep': set(),
}
SELF_TARGETS = {'user', 'users-field', 'user-and-allies', 'user-or-ally', 'ally', 'all-allies'}
# Golpes que mexem no campo inteiro (clima, terreno, salas) ou no lado do oponente (armadilhas)
FIELD_TARGETS = {'entire-field', 'opponents-field', 'all-pokemon'}
MAX_STAGE = 6


# ---------- estágios ----------

def stage_multiplier(stage):
    return (2 + stage) / 2 if stage >= 0 else 2 / (2 - stage)


def accuracy_multiplier(stage):
    return (3 + stage) / 3 if stage >= 0 else 3 / (3 - stage)


def effective_stat(combatant, stat, ignore_drops=False, ignore_boosts=False, field=None):
    """
    Valor do atributo com os estágios (+1, -1...) aplicados.
    Velocidade: paralisia corta pela metade e Tailwind (do lado) dobra.
    Wonder Room (campo): troca Defesa e Defesa Especial.
    """
    if field is not None and field.room('wonder_room') and stat in ('defense', 'special-defense'):
        raw_stat = 'special-defense' if stat == 'defense' else 'defense'
    else:
        raw_stat = stat
    stage = combatant.stages.get(stat, 0)
    if ignore_drops:
        stage = max(stage, 0)
    if ignore_boosts:
        stage = min(stage, 0)
    value = getattr(combatant, STAT_ATTRS[raw_stat]) * stage_multiplier(stage)
    if stat == 'speed':
        if combatant.status == 'paralysis':
            value /= 2
        if field is not None and field.side(combatant).get('tailwind'):
            value *= 2
    return max(1, int(value))


# ---------- tipos e chão ----------

def has_type(combatant, type_name):
    return type_name in [t for t in combatant.types if t]


def is_grounded(combatant, field=None):
    """
    Está no chão? (terrenos, Spikes, Toxic Spikes, Sticky Web e golpes de Terra dependem disso)
    Gravidade, Ingrain e Smack Down prendem no chão; Voador, Magnet Rise e Telekinesis tiram.
    """
    volatile = combatant.volatile
    if (field is not None and field.room('gravity')) or volatile.get('ingrain') or volatile.get('grounded'):
        return True
    if has_type(combatant, 'flying') or volatile.get('magnet_rise') or volatile.get('telekinesis'):
        return False
    return True


def foe_caused(target, source):
    """O efeito veio do oponente? (Safeguard e Mist só bloqueiam o que vem do oponente)"""
    return source is not None and source is not target


# ---------- HP ----------

def heal(combatant, amount):
    """Cura até o HP máximo. Heal Block impede. Devolve quanto curou."""
    if combatant.volatile.get('heal_block') or combatant.is_fainted:
        return 0
    healed = max(0, min(amount, combatant.max_hp - combatant.current_hp))
    combatant.current_hp += healed
    return healed


def lose_hp(combatant, amount):
    """Perde HP direto (veneno, Leech Seed, custo de golpe...). Devolve quanto perdeu."""
    amount = max(0, min(amount, combatant.current_hp))
    combatant.current_hp -= amount
    return amount


def fraction(combatant, divisor):
    """1/divisor do HP máximo (mínimo 1), como nos jogos."""
    return max(1, combatant.max_hp // divisor)


# ---------- condições ----------

def status_blocked(target, ailment, field=None, source=None):
    """Motivo para a condição não pegar (texto vazio = pode pegar)."""
    if target.status:
        return 'já tem condição'
    immune = STATUS_IMMUNE_TYPES.get(ailment, set())
    if any(t in immune for t in target.types if t):
        return 'imune'
    if field is not None:
        if foe_caused(target, source) and field.side(target).get('safeguard'):
            return 'safeguard'
        grounded = is_grounded(target, field)
        if field.terrain == 'misty' and grounded:
            return 'misty'
        if ailment == 'sleep' and field.terrain == 'electric' and grounded:
            return 'electric'
        if ailment == 'freeze' and field.weather == 'sun':
            return 'sun'
        if ailment == 'sleep' and field.room('uproar'):
            return 'uproar'
    return ''


def inflict(target, ailment, rng, messages, primary, field=None, source=None):
    """
    Tenta causar uma condição. primary=True quando é o efeito principal do golpe (aí aparece
    "Mas falhou!" se não pegar). Devolve True se pegou.
    """
    if ailment not in STATUS_INFLICTED:
        if primary:
            messages.append("Mas falhou!")
        return False
    reason = status_blocked(target, ailment, field, source)
    if reason:
        if primary:
            if reason == 'safeguard':
                messages.append(f"{target.name} está protegido pelo Safeguard!")
            elif reason in ('misty', 'electric'):
                messages.append(f"O terreno protegeu {target.name}!")
            else:
                messages.append("Mas falhou!")
        return False
    target.status = ailment
    if ailment == 'sleep':
        target.sleep_turns = rng.randint(1, 3)
    if ailment == 'toxic':
        target.volatile['toxic_turns'] = 1   # o dano começa em 1/16 e cresce a cada turno
    messages.append(f"{target.name} {STATUS_INFLICTED[ailment]}!")
    return True


def cure_status(combatant):
    had = combatant.status
    combatant.status = ''
    combatant.sleep_turns = 0
    combatant.volatile.pop('toxic_turns', None)
    combatant.volatile.pop('nightmare', None)
    return had


def confuse(target, rng, messages, primary, field=None, source=None):
    """Deixa o alvo confuso por 2 a 5 turnos (contados quando ele tenta agir)."""
    if target.volatile.get('confusion'):
        if primary:
            messages.append(f"{target.name} já está confuso!")
        return False
    if field is not None:
        if foe_caused(target, source) and field.side(target).get('safeguard'):
            if primary:
                messages.append(f"{target.name} está protegido pelo Safeguard!")
            return False
        if field.terrain == 'misty' and is_grounded(target, field):
            if primary:
                messages.append(f"O terreno protegeu {target.name}!")
            return False
    target.volatile['confusion'] = max(2, min(5, rng.randint(2, 5)))
    messages.append(f"{target.name} ficou confuso!")
    return True


# ---------- atributos ----------

def change_stats(target, changes, messages, field=None, source=None):
    """
    Aplica mudanças de estágio [{'stat': 'attack', 'change': -1}, ...].
    Mist (lado do alvo) bloqueia QUEDAS causadas pelo oponente. Devolve True se algo mudou.
    """
    changed = False
    mist_warned = False
    for change in changes:
        stat, amount = change['stat'], change['change']
        if stat not in STAT_LABELS or not amount:
            continue
        if (amount < 0 and field is not None and foe_caused(target, source)
                and field.side(target).get('mist')):
            if not mist_warned:
                messages.append(f"{target.name} está protegido pelo Mist!")
                mist_warned = True
            continue
        current = target.stages.get(stat, 0)
        new = max(-MAX_STAGE, min(MAX_STAGE, current + amount))
        label = STAT_LABELS[stat]
        if new == current:
            word = 'subir' if amount > 0 else 'cair'
            messages.append(f"{label.capitalize()} de {target.name} não pode {word} mais!")
            continue
        target.stages[stat] = new
        changed = True
        if amount > 0:
            target.stats_raised = True
            verb = {1: 'aumentou', 2: 'aumentou muito'}.get(amount, 'aumentou drasticamente')
        else:
            target.stats_lowered = True
            verb = {-1: 'diminuiu', -2: 'diminuiu muito'}.get(amount, 'diminuiu drasticamente')
        messages.append(f"{label.capitalize()} de {target.name} {verb}!")
    return changed
