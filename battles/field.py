"""
Estado do CAMPO de batalha: clima, terreno, efeitos de sala e condições de cada lado.

É salvo em Battle.field (JSON) entre um turno e outro, pelo services.py.
Lados: '1' = jogador, '2' = selvagem/oponente (a chave é texto por causa do JSON).

Duração (regra oficial, sem itens): clima e terreno 5 turnos; Reflect, Light Screen, Aurora Veil,
Mist, Safeguard e Lucky Chant 5 turnos; Tailwind 4; Trick Room, Gravity, Magic Room, Wonder Room,
Mud Sport e Water Sport 5. Contagem regressiva no fim de cada turno (volatile.end_of_turn).

Climas: 'sun', 'rain', 'sand', 'hail' (granizo da geração 8: 1/16 de dano em quem não é Gelo)
e 'snow' (neve da geração 9: Defesa x1,5 para Gelo, sem dano).
Terrenos (só afetam quem está no chão, ver effects.is_grounded): 'electric', 'grassy', 'misty', 'psychic'.
"""


def _empty_side():
    return {}


class Field:
    """
    Campo da batalha. Tudo fica em dicionários simples para salvar como JSON.
        weather / weather_turns, terrain / terrain_turns
        rooms: {'trick_room': turnos, 'gravity': ..., 'magic_room', 'wonder_room', 'mud_sport',
                'water_sport', 'fairy_lock'}
        sides: {'1': {...}, '2': {...}} com chaves como 'reflect': turnos, 'spikes': camadas,
               'stealth_rock': True, 'wish': {...}, 'future': {...}
        last_move: último golpe usado na batalha (Copycat)
    Só durante o turno (não é salvo): outcome (fim de batalha por Roar/Teleport), ion_deluge,
    guards (Quick Guard / Wide Guard / Crafty Shield / Mat Block do turno).
    """

    def __init__(self, data=None):
        data = dict(data or {})
        self.weather = data.get('weather', '')
        self.weather_turns = data.get('weather_turns', 0)
        self.terrain = data.get('terrain', '')
        self.terrain_turns = data.get('terrain_turns', 0)
        self.rooms = dict(data.get('rooms') or {})
        sides = data.get('sides') or {}
        self.sides = {'1': dict(sides.get('1') or {}), '2': dict(sides.get('2') or {})}
        self.last_move = data.get('last_move', '')
        self.turn = data.get('turn', 1)
        # Só durante o turno
        self.outcome = None          # {'status': 'ended' | 'fled', 'message': '...'}
        self.ion_deluge = False
        self.guards = {'1': set(), '2': set()}
        # Função opcional que busca um golpe pelo nome (Metronome, Nature Power...).
        # O services.py coloca uma que lê o banco; nos testes pode ficar None.
        self.move_lookup = None
        self.random_move = None
        # ---------- PvP (battles/pvp.py; nada disso é salvo) ----------
        # pvp=True: batalha entre jogadores. Roar/Whirlwind/Dragon Tail forçam TROCA (em vez de
        # encerrar a batalha) e U-turn, Volt Switch, Baton Pass... trocam quem usou.
        self.pvp = False
        # Pedidos de troca feitos durante o golpe: [(lado, tipo)], tipo = 'drag' (Roar: entra um
        # aleatório), 'pivot' (U-turn: entra o próximo da equipe), 'baton' (Baton Pass: passa os
        # estágios) ou 'shed_tail' (passa um substituto). O run_turn atende logo depois do golpe.
        self.switch_requests = []
        # Função colocada pelo pvp.py: switch_in(combatente_que_sai, tipo) -> (combatente_que_entra,
        # [frases]) ou None se não há ninguém para entrar. Sem ela (batalha selvagem), não há troca.
        self.switch_in = None

    def to_dict(self):
        return {
            'weather': self.weather, 'weather_turns': self.weather_turns,
            'terrain': self.terrain, 'terrain_turns': self.terrain_turns,
            'rooms': {k: v for k, v in self.rooms.items() if v},
            'sides': {key: {k: v for k, v in side.items() if v} for key, side in self.sides.items()},
            'last_move': self.last_move,
            'turn': self.turn,
        }

    # ---------- lados ----------

    def side(self, combatant_or_side):
        """Condições do lado de um combatente (ou do lado 1/2)."""
        key = combatant_or_side if isinstance(combatant_or_side, (int, str)) else combatant_or_side.side
        return self.sides[str(key or 1)]

    def foe_side(self, combatant):
        return self.sides['2' if str(combatant.side or 1) == '1' else '1']

    # ---------- clima ----------

    def set_weather(self, weather, turns=5):
        if self.weather == weather:
            return False
        self.weather, self.weather_turns = weather, turns
        return True

    def set_terrain(self, terrain, turns=5):
        if self.terrain == terrain:
            return False
        self.terrain, self.terrain_turns = terrain, turns
        return True

    def room(self, name):
        return self.rooms.get(name, 0) > 0


WEATHER_START = {
    'sun': 'O sol ficou forte!', 'rain': 'Começou a chover!', 'sand': 'Uma tempestade de areia começou!',
    'hail': 'Começou a cair granizo!', 'snow': 'Começou a nevar!',
}
WEATHER_END = {
    'sun': 'O sol voltou ao normal.', 'rain': 'A chuva parou.', 'sand': 'A tempestade de areia acabou.',
    'hail': 'O granizo parou.', 'snow': 'A neve parou.',
}
WEATHER_LABELS = {'sun': 'Sol forte', 'rain': 'Chuva', 'sand': 'Tempestade de areia',
                  'hail': 'Granizo', 'snow': 'Neve'}
TERRAIN_START = {
    'electric': 'Uma corrente elétrica percorre o campo!', 'grassy': 'A grama cresceu pelo campo!',
    'misty': 'Uma névoa cobriu o campo!', 'psychic': 'O campo ficou estranho!',
}
TERRAIN_END = {
    'electric': 'A eletricidade sumiu do campo.', 'grassy': 'A grama sumiu do campo.',
    'misty': 'A névoa sumiu do campo.', 'psychic': 'O campo voltou ao normal.',
}
TERRAIN_LABELS = {'electric': 'Terreno elétrico', 'grassy': 'Terreno de grama',
                  'misty': 'Terreno nebuloso', 'psychic': 'Terreno psíquico'}
ROOM_LABELS = {'trick_room': 'Trick Room', 'gravity': 'Gravidade', 'magic_room': 'Magic Room',
               'wonder_room': 'Wonder Room', 'mud_sport': 'Mud Sport', 'water_sport': 'Water Sport'}
SIDE_LABELS = {'reflect': 'Reflect', 'light_screen': 'Light Screen', 'aurora_veil': 'Aurora Veil',
               'mist': 'Mist', 'safeguard': 'Safeguard', 'tailwind': 'Tailwind',
               'lucky_chant': 'Lucky Chant', 'spikes': 'Spikes', 'toxic_spikes': 'Toxic Spikes',
               'stealth_rock': 'Stealth Rock', 'sticky_web': 'Sticky Web'}
