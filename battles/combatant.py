from dataclasses import asdict, dataclass, field
from pokedex.services import obter_golpes_por_nivel
from .move_data import MOVE_OVERRIDES
from .stats import calculate_hp, calculate_stat
from .volatile import move_restriction

IV_PADRAO_SELVAGEM = 15


@dataclass
class BattleMove:
    name: str
    type: str
    category: str          # 'fisico', 'especial' ou 'status'
    power: int | None
    accuracy: int | None   # None = golpe que nunca erra
    priority: int = 0
    move_id: int | None = None   # id do Move no banco (None no Struggle)
    pp: int = 10

    # Efeitos (vêm do comando popular_efeitos_golpes; ver pokedex/models.py -> Move)
    target: str = ''              # 'user' = o golpe mira em quem usa (ex.: Swords Dance)
    effect_category: str = ''     # ex.: 'damage-ailment', 'damage-raise', 'net-good-stats', 'heal'
    ailment: str = ''             # 'paralysis', 'burn', 'poison', 'sleep', 'freeze'...
    ailment_chance: int = 0
    stat_changes: list = field(default_factory=list)   # [{'stat': 'attack', 'change': -1}]
    stat_chance: int = 0
    drain: int = 0                # % do dano que volta em HP (negativo = recuo)
    healing: int = 0              # % do HP máximo curado
    flinch_chance: int = 0
    crit_rate: int = 0
    min_hits: int | None = None
    max_hits: int | None = None


@dataclass
class Combatant:
    name: str
    level: int
    types: list
    max_hp: int
    current_hp: int
    attack: int
    defense: int
    sp_attack: int
    sp_defense: int
    speed: int
    moves: list = field(default_factory=list)

    # Estado da batalha (salvo no BattleParticipant entre um turno e outro)
    stages: dict = field(default_factory=dict)    # {'attack': +1, 'defense': -2, ...} de -6 a +6
    status: str = ''                              # '', 'paralysis', 'burn', 'poison', 'sleep', 'freeze'
    sleep_turns: int = 0                          # turnos de sono que ainda faltam
    pp_used: dict = field(default_factory=dict)   # {'<id do Move>': quantos PP já gastou}

    # Efeitos "voláteis" (confusão, Leech Seed, golpe carregando, Substitute...): dicionário
    # salvo como JSON em BattleParticipant.volatile. Chaves e regras em battles/volatile.py.
    volatile: dict = field(default_factory=dict)

    # Contexto preenchido pelo services.py (não é salvo)
    side: int = 0                      # 1 = jogador, 2 = selvagem (lado do Field)
    weight: float = 0.0                # peso em kg (0 = desconhecido: golpes de peso usam poder 60)
    ivs: dict = field(default_factory=dict)   # Hidden Power usa os IVs
    base_attack: int = 0               # ataque base da espécie (Beat Up)
    can_switch: bool = False           # tem alguém da equipe para entrar (Healing Wish, Memento...)
    party_attacks: list = field(default_factory=list)   # ataque base de quem pode lutar (Beat Up)
    fainted_allies: int = 0            # quantos da equipe já desmaiaram nesta batalha (Last Respects)

    # Só durante o turno (não é salvo)
    damage_taken: int = 0              # dano recebido neste turno (Counter, Mirror Coat...)
    damage_taken_category: str = ''
    flinched: bool = False             # recuou: perde a vez neste turno
    has_moved: bool = False            # já agiu neste turno (Sucker Punch, Payback...)
    chosen_move: object = None         # golpe escolhido para o turno (Sucker Punch, Me First)
    protected: str = ''                # nome do golpe de proteção usado neste turno
    endured: bool = False              # Endure: aguenta com 1 de HP neste turno
    hit_by_foe: bool = False           # levou dano do oponente neste turno (Revenge, Avalanche)
    stats_lowered: bool = False        # algum atributo caiu neste turno (Lash Out)
    stats_raised: bool = False         # algum atributo subiu neste turno (Burning Jealousy)
    turn_flags: dict = field(default_factory=dict)   # Focus Punch, Beak Blast, Magic Coat, Snatch...

    @property
    def is_fainted(self):
        return self.current_hp <= 0

    def pp_left(self, move):
        """PP que ainda sobra desse golpe (None no Struggle, que não gasta PP)."""
        if move.move_id is None:
            return None
        return max(0, move.pp - self.pp_used.get(str(move.move_id), 0))

    def usable_moves(self, opponent=None, field=None):
        """
        Golpes que ainda têm PP e não estão bloqueados (Disable, Taunt, Encore, Torment,
        Heal Block, Throat Chop, Imprison, Gravity). Sem nenhum, o pokemon usa Struggle.
        """
        return [m for m in self.moves if self.pp_left(m) != 0
                and not move_restriction(self, m, opponent, field)]

    def spend_pp(self, move):
        if move.move_id is not None:
            key = str(move.move_id)
            self.pp_used[key] = self.pp_used.get(key, 0) + 1


def _to_battle_move(move):
    """
    Converte um Move do banco para o formato leve usado na batalha.
    Golpes com regra especial que a PokeAPI não descreve recebem os efeitos de
    move_data.MOVE_OVERRIDES (ex.: golpes da geração 9 vêm sem efeitos).
    """
    battle_move = BattleMove(
        name=move.nome,
        type=move.tipo,
        category=move.categoria,
        power=move.poder,
        accuracy=move.precisao,
        priority=move.prioridade,
        move_id=move.pk,
        pp=move.pp,
        target=move.alvo,
        effect_category=move.categoria_efeito,
        ailment='' if move.efeito_status == 'none' else move.efeito_status,
        ailment_chance=move.chance_status,
        stat_changes=list(move.mudancas_atributo or []),
        stat_chance=move.chance_atributo,
        drain=move.dreno,
        healing=move.cura,
        flinch_chance=move.chance_recuo,
        crit_rate=move.taxa_critico,
        min_hits=move.min_golpes,
        max_hits=move.max_golpes,
    )
    for key, value in MOVE_OVERRIDES.get(move.nome, {}).items():
        setattr(battle_move, key, value)
    return battle_move


def move_to_dict(move):
    """BattleMove -> dicionário (para salvar golpes copiados por Mimic/Sketch/Transform)."""
    return asdict(move)


def move_from_dict(data):
    return BattleMove(**data)


STAT_FIELDS = ('attack', 'defense', 'sp_attack', 'sp_defense', 'speed')


def apply_volatile_overrides(combatant):
    """
    Aplica na ficha o que os efeitos voláteis mudam de forma "permanente" na batalha:
    Transform (tipos, atributos, golpes), Mimic/Sketch (golpe trocado), Soak/Conversion
    (tipos), Power Trick/Power Split/Speed Swap (atributos) e Autotomize (peso).
    Chamado pelo services.to_combatant depois de carregar o volatile salvo.
    """
    volatile = combatant.volatile
    transform = volatile.get('transform')
    if transform:
        combatant.types = list(transform['types'])
        for stat in STAT_FIELDS:
            setattr(combatant, stat, transform['stats'][stat])
        combatant.moves = [move_from_dict(m) for m in transform['moves']]
        combatant.weight = transform.get('weight', combatant.weight)
    for index, data in (volatile.get('move_slots') or {}).items():
        index = int(index)
        if index < len(combatant.moves):
            combatant.moves[index] = move_from_dict(data)
    if volatile.get('types'):
        combatant.types = list(volatile['types'])
    for stat, value in (volatile.get('stats') or {}).items():
        setattr(combatant, stat, value)
    if volatile.get('weight_loss'):
        combatant.weight = max(0.1, combatant.weight - volatile['weight_loss']) if combatant.weight else 0
    return combatant


def _build(especie, level, ivs, moves, name):
    max_hp = calculate_hp(especie.hp_base, ivs['iv_hp'], level)
    # peso: a PokeAPI dá em hectogramas (69 = 6,9 kg). Vazio = ainda não importado (popular_peso).
    weight = (especie.peso or 0) / 10
    return Combatant(
        name=name,
        level=level,
        types=[especie.tipo_primario, especie.tipo_secundario],
        max_hp=max_hp,
        current_hp=max_hp,
        attack=calculate_stat(especie.ataque_base, ivs['iv_ataque'], level),
        defense=calculate_stat(especie.defesa_base, ivs['iv_defesa'], level),
        sp_attack=calculate_stat(especie.ataque_especial_base, ivs['iv_ataque_especial'], level),
        sp_defense=calculate_stat(especie.defesa_especial_base, ivs['iv_defesa_especial'], level),
        speed=calculate_stat(especie.velocidade_base, ivs['iv_velocidade'], level),
        moves=[_to_battle_move(m) for m in moves],
        weight=weight,
        ivs=dict(ivs),
        base_attack=especie.ataque_base,
    )


def combatant_from_captured(pokemon_capturado):
    """Monta a ficha de batalha de um pokemon que o jogador já capturou."""
    ivs = {
        'iv_hp': pokemon_capturado.iv_hp,
        'iv_ataque': pokemon_capturado.iv_ataque,
        'iv_defesa': pokemon_capturado.iv_defesa,
        'iv_ataque_especial': pokemon_capturado.iv_ataque_especial,
        'iv_defesa_especial': pokemon_capturado.iv_defesa_especial,
        'iv_velocidade': pokemon_capturado.iv_velocidade,
    }
    name = pokemon_capturado.apelido or pokemon_capturado.especie.nome
    moves = pokemon_capturado.movimentos_atuais.all()
    return _build(pokemon_capturado.especie, pokemon_capturado.nivel, ivs, moves, name)


def combatant_from_species(especie, level, ivs=None):
    """Monta a ficha de um pokemon selvagem (que não existe no banco)."""
    if ivs is None:
        ivs = {chave: IV_PADRAO_SELVAGEM for chave in (
            'iv_hp', 'iv_ataque', 'iv_defesa',
            'iv_ataque_especial', 'iv_defesa_especial', 'iv_velocidade',
        )}
    moves = obter_golpes_por_nivel(especie, level)
    return _build(especie, level, ivs, moves, especie.nome)
