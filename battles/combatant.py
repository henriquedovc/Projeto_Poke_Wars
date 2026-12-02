from dataclasses import dataclass, field
from pokedex.services import obter_golpes_por_nivel
from .stats import calculate_hp, calculate_stat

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

    # Só durante o turno (não é salvo)
    damage_taken: int = 0              # dano recebido neste turno (Counter, Mirror Coat...)
    damage_taken_category: str = ''
    flinched: bool = False             # recuou: perde a vez neste turno

    @property
    def is_fainted(self):
        return self.current_hp <= 0

    def pp_left(self, move):
        """PP que ainda sobra desse golpe (None no Struggle, que não gasta PP)."""
        if move.move_id is None:
            return None
        return max(0, move.pp - self.pp_used.get(str(move.move_id), 0))

    def usable_moves(self):
        """Golpes que ainda têm PP."""
        return [m for m in self.moves if self.pp_left(m) != 0]

    def spend_pp(self, move):
        if move.move_id is not None:
            key = str(move.move_id)
            self.pp_used[key] = self.pp_used.get(key, 0) + 1


def _to_battle_move(move):
    """Converte um Move do banco para o formato leve usado na batalha."""
    return BattleMove(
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


def _build(especie, level, ivs, moves, name):
    max_hp = calculate_hp(especie.hp_base, ivs['iv_hp'], level)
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
