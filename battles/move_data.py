"""
Tabelas de golpes com regras especiais (só dados, sem lógica).

Por que existe: a PokeAPI dá poder, precisão e alguns efeitos ("meta") de cada golpe, mas
NÃO dá as "flags" dos jogos (faz contato? é som? passa pelo Protect?) nem diz quais golpes
carregam por 2 turnos, prendem o alvo, precisam recarregar etc. Essas listas foram montadas
à mão a partir das regras oficiais (Bulbapedia / geração 9) e usam o nome do golpe na PokeAPI
(o campo Move.nome, ex.: 'solar-beam').

⚠ Se o comando popular_movimentos trouxer golpes novos com regra especial, adicione aqui.
⚠ Os 50 golpes da geração 9 vêm da PokeAPI SEM o campo "meta" (efeitos vazios): os efeitos
  deles estão em MOVE_OVERRIDES, aplicados em combatant._to_battle_move.
"""

# ---------- protegido / contato / som ----------

# Família do Protect: bloqueiam golpes no turno. 'status' = também bloqueia golpes de status.
PROTECT_MOVES = {
    'protect': {'blocks_status': True},
    'detect': {'blocks_status': True},
    'spiky-shield': {'blocks_status': True, 'contact': 'damage'},       # contato: perde 1/8 do HP
    'baneful-bunker': {'blocks_status': True, 'contact': 'poison'},     # contato: envenena
    'burning-bulwark': {'blocks_status': True, 'contact': 'burn'},      # contato: queima
    'kings-shield': {'blocks_status': False, 'contact': ('attack', -1)},
    'obstruct': {'blocks_status': False, 'contact': ('defense', -2)},
    'silk-trap': {'blocks_status': False, 'contact': ('speed', -1)},
}
# Usar seguidas: cada uso seguido com sucesso divide a chance por 3 (1, 1/3, 1/9...).
# Endure conta junto (regra oficial).
CONSECUTIVE_PROTECT = set(PROTECT_MOVES) | {'endure'}

# Golpes que passam pelo Protect. Os 4 primeiros também QUEBRAM a proteção.
BREAK_PROTECT = {'feint', 'shadow-force', 'phantom-force', 'hyperspace-hole', 'hyperspace-fury'}
BYPASS_PROTECT = BREAK_PROTECT | {
    'hyper-drill', 'mighty-cleave', 'roar', 'whirlwind', 'mean-look', 'block', 'spider-web',
    'perish-song', 'psych-up', 'role-play', 'sketch', 'transform', 'curse', 'play-nice',
    'tearful-look', 'confide', 'conversion-2', 'acupressure', 'future-sight', 'doom-desire',
    'bestow', 'decorate',
}

# Golpes FÍSICOS que NÃO fazem contato (todos os outros físicos fazem) e ESPECIAIS que fazem.
# Contato importa para King's Shield, Spiky Shield, Baneful Bunker, Burning Bulwark e Beak Blast.
PHYSICAL_NO_CONTACT = {
    'aqua-cutter', 'attack-order', 'barb-barrage', 'barrage', 'beat-up', 'bone-club', 'bone-rush',
    'bonemerang', 'bulldoze', 'bullet-seed', 'diamond-storm', 'dragon-darts', 'drum-beating',
    'earthquake', 'egg-bomb', 'explosion', 'feint', 'fissure', 'fling', 'fusion-bolt', 'grav-apple',
    'gunk-shot', 'ice-shard', 'icicle-crash', 'icicle-spear', 'ivy-cudgel', 'lands-wrath', 'leafage',
    'magnet-bomb', 'magnitude', 'metal-burst', 'meteor-assault', 'natural-gift', 'order-up', 'pay-day',
    'petal-blizzard', 'pin-missile', 'poison-sting', 'precipice-blades', 'present', 'psycho-cut',
    'pyro-ball', 'razor-leaf', 'rock-blast', 'rock-slide', 'rock-throw', 'rock-tomb', 'rock-wrecker',
    'sacred-fire', 'salt-cure', 'sand-tomb', 'secret-power', 'seed-bomb', 'self-destruct',
    'sky-attack', 'smack-down', 'spike-cannon', 'spirit-shackle', 'stone-edge', 'thousand-arrows',
    'thousand-waves', 'twineedle', 'bide',
}
SPECIAL_CONTACT = {'draining-kiss', 'grass-knot', 'petal-dance', 'wring-out', 'trump-card',
                   'electro-drift', 'infestation'}

# Golpes de som: passam pelo Substitute e são bloqueados pelo Throat Chop.
SOUND_MOVES = {
    'boomburst', 'bug-buzz', 'chatter', 'clanging-scales', 'clangorous-soul', 'confide',
    'disarming-voice', 'echoed-voice', 'grass-whistle', 'growl', 'heal-bell', 'howl', 'hyper-voice',
    'metal-sound', 'noble-roar', 'overdrive', 'parting-shot', 'perish-song', 'relic-song', 'roar',
    'round', 'screech', 'sing', 'snarl', 'snore', 'sparkling-aria', 'supersonic', 'uproar',
}

# Golpes de pó: Grama é imune (geração 6+).
POWDER_MOVES = {'cotton-spore', 'magic-powder', 'poison-powder', 'powder', 'rage-powder',
                'sleep-powder', 'spore', 'stun-spore'}

# Golpes de status contra o alvo que PASSAM pelo Substitute (além dos de som).
SUB_BYPASS = SOUND_MOVES | {
    'roar', 'whirlwind', 'curse', 'spite', 'disable', 'encore', 'taunt', 'torment', 'foresight',
    'odor-sleuth', 'miracle-eye', 'psych-up', 'role-play', 'sketch', 'conversion-2', 'play-nice',
    'transform', 'imprison', 'heal-block', 'gravity', 'haze', 'perish-song', 'future-sight',
    'doom-desire', 'instruct', 'skill-swap', 'speed-swap', 'power-split', 'guard-split',
}

# ---------- golpes de 2 turnos ----------

# Carregam no 1º turno e atacam no 2º. 'stat' = muda atributo de quem usa ao carregar.
# 'skip_weather' = clima em que o golpe ataca na hora (sem carregar).
CHARGE_MOVES = {
    'solar-beam': {'msg': 'absorveu luz!', 'skip_weather': 'sun'},
    'solar-blade': {'msg': 'absorveu luz!', 'skip_weather': 'sun'},
    'razor-wind': {'msg': 'criou um redemoinho!'},
    'skull-bash': {'msg': 'abaixou a cabeça!', 'stat': ('defense', 1)},
    'sky-attack': {'msg': 'está envolto por uma luz forte!'},
    'freeze-shock': {'msg': 'está envolto por uma luz gelada!'},
    'ice-burn': {'msg': 'está envolto por um ar congelante!'},
    'geomancy': {'msg': 'está absorvendo energia!'},
    'meteor-beam': {'msg': 'está transbordando de energia espacial!', 'stat': ('special-attack', 1)},
    'electro-shot': {'msg': 'absorveu eletricidade!', 'stat': ('special-attack', 1),
                     'skip_weather': 'rain'},
}
# Semi-invulneráveis: no 1º turno o pokemon some (céu, subsolo, água, sombra).
SEMI_INVULNERABLE_MOVES = {
    'fly': ('fly', 'voou bem alto!'),
    'bounce': ('fly', 'saltou bem alto!'),
    'dig': ('dig', 'cavou um buraco!'),
    'dive': ('dive', 'mergulhou!'),
    'phantom-force': ('shadow', 'sumiu num piscar de olhos!'),
    'shadow-force': ('shadow', 'sumiu num piscar de olhos!'),
    'sky-drop': ('fly', 'levou o alvo para o céu!'),
}
# Quem acerta um pokemon semi-invulnerável (e com dano dobrado em alguns casos).
HITS_INVULNERABLE = {
    'fly': {'gust': 2, 'twister': 2, 'thunder': 1, 'hurricane': 1, 'sky-uppercut': 1,
            'smack-down': 1, 'thousand-arrows': 1},
    'dig': {'earthquake': 2, 'magnitude': 2, 'fissure': 1},
    'dive': {'surf': 2, 'whirlpool': 2},
    'shadow': {},
}
# Precisam recarregar no turno seguinte (se acertaram).
RECHARGE_MOVES = {'hyper-beam', 'giga-impact', 'blast-burn', 'frenzy-plant', 'hydro-cannon',
                  'rock-wrecker', 'roar-of-time', 'prismatic-laser', 'eternabeam', 'meteor-assault'}
# Fúria: 2 ou 3 turnos seguidos e depois fica confuso.
RAMPAGE_MOVES = {'outrage', 'thrash', 'petal-dance', 'raging-fury'}
# Rolam por até 5 turnos dobrando o poder (Defense Curl antes dobra de novo).
ROLLOUT_MOVES = {'rollout', 'ice-ball'}

# ---------- outros grupos ----------

# Quem usa desmaia (mesmo se errar).
SELF_KO_MOVES = {'explosion', 'self-destruct', 'misty-explosion'}
# Quem usa perde metade do HP máximo (mesmo se errar).
HALF_HP_COST_MOVES = {'mind-blown', 'steel-beam', 'chloroblast'}
# Errou (ou o alvo era imune/protegido): quem usa perde metade do HP máximo.
CRASH_MOVES = {'high-jump-kick', 'jump-kick', 'axe-kick', 'supercell-slam'}
# Só funcionam no primeiro turno de quem usa em campo.
FIRST_TURN_MOVES = {'fake-out', 'first-impression', 'mat-block'}
# Prendem o alvo de 4 a 5 turnos (1/8 do HP por turno; não dá para fugir).
BINDING_MOVES = {'bind', 'wrap', 'fire-spin', 'whirlpool', 'sand-tomb', 'clamp', 'infestation',
                 'magma-storm', 'snap-trap', 'thunder-cage'}
# Impedem a fuga (sem dano por turno).
NO_ESCAPE_MOVES = {'mean-look', 'block', 'spider-web', 'anchor-shot', 'spirit-shackle',
                   'thousand-waves', 'jaw-lock'}
# Quebram Reflect / Light Screen / Aurora Veil do alvo antes do dano.
SCREEN_BREAKERS = {'brick-break', 'psychic-fangs', 'raging-bull'}
# Tiram armadilhas, Leech Seed e prisão de quem usa.
SPINNERS = {'rapid-spin', 'mortal-spin'}
# Descongelam quem usa (golpes de fogo "quentes").
DEFROST_MOVES = {'flame-wheel', 'sacred-fire', 'flare-blitz', 'fusion-flare', 'scald',
                 'steam-eruption', 'burn-up', 'pyro-ball', 'hydro-steam'}
# Dano dobrado contra quem usou Minimize (e sempre acertam).
MINIMIZE_PUNISHERS = {'stomp', 'body-slam', 'dragon-rush', 'heat-crash', 'heavy-slam',
                      'steamroller', 'flying-press', 'double-iron-bash', 'malicious-moonsault',
                      'supercell-slam'}
# Ignoram os estágios de defesa/evasão do alvo.
IGNORE_DEFENSE_STAGES = {'sacred-sword', 'chip-away', 'darkest-lariat'}
# Especiais que usam a DEFESA física do alvo.
SPECIAL_VS_DEFENSE = {'psyshock', 'psystrike', 'secret-sword'}
# Sempre deixam o alvo com pelo menos 1 de HP.
FALSE_SWIPE_MOVES = {'false-swipe', 'hold-back'}
# Prioridade bloqueada pelo terreno psíquico / Quick Guard: prioridade > 0.
# Golpes que acertam vários alvos (Wide Guard bloqueia).
SPREAD_TARGETS = {'all-opponents', 'all-other-pokemon'}
# Saem de campo / trocam. Na batalha selvagem não há troca de pokemon, então U-turn, Volt Switch
# e Flip Turn só causam dano e estes falham. No PvP (battles/pvp.py) baton-pass e shed-tail
# funcionam (ally-switch continua falhando: é golpe de dupla).
SWITCH_ONLY_MOVES = {'baton-pass', 'shed-tail', 'ally-switch'}
PVP_SWITCH_MOVES = {'baton-pass', 'shed-tail'}
# No PvP, quem usa estes golpes (e acerta) troca com o próximo pronto da equipe logo depois.
# ⚠ Teleport, Baton Pass e Shed Tail têm handler próprio em status_moves.py.
PIVOT_MOVES = {'u-turn', 'volt-switch', 'flip-turn', 'parting-shot', 'chilly-reception'}
# Só fazem sentido em batalha em dupla: falham na batalha 1x1 (regra oficial).
DOUBLES_ONLY_MOVES = {'after-you', 'quash', 'follow-me', 'rage-powder', 'spotlight',
                      'helping-hand', 'aromatic-mist', 'ally-switch', 'coaching', 'hold-hands'}
# Dependem de itens segurados, que este jogo não tem: falham.
ITEM_MOVES_FAIL = {'fling', 'natural-gift', 'trick', 'switcheroo', 'bestow', 'recycle',
                   'belch', 'stuff-cheeks', 'teatime', 'poltergeist'}
# Dependem de habilidades, que este jogo não tem: falham.
ABILITY_MOVES_FAIL = {'entrainment', 'gastro-acid', 'role-play', 'simple-beam', 'skill-swap',
                      'worry-seed', 'gear-up', 'magnetic-flux', 'doodle'}
# Dependem de gênero, que este jogo não tem: falham (como contra pokémon sem gênero).
GENDER_MOVES_FAIL = {'attract', 'captivate'}
# Curam o status de quem usa.
CURE_SELF_MOVES = {'refresh', 'heal-bell', 'aromatherapy', 'jungle-healing', 'lunar-blessing',
                   'take-heart'}

# Golpes que não podem ser repetidos/copiados por Encore, Mimic, Metronome, Sleep Talk etc.
NOT_CALLABLE = {
    'assist', 'copycat', 'metronome', 'mimic', 'mirror-move', 'sketch', 'sleep-talk', 'me-first',
    'nature-power', 'transform', 'struggle', 'chatter', 'counter', 'mirror-coat', 'metal-burst',
    'protect', 'detect', 'endure', 'kings-shield', 'spiky-shield', 'baneful-bunker', 'obstruct',
    'silk-trap', 'burning-bulwark', 'destiny-bond', 'focus-punch', 'feint', 'follow-me',
    'rage-powder', 'snatch', 'helping-hand', 'bide', 'beak-blast', 'shell-trap', 'switcheroo',
    'trick', 'thief', 'covet', 'dynamax-cannon', 'instruct', 'encore',
}
NOT_ENCORABLE = {'encore', 'mimic', 'mirror-move', 'sketch', 'sleep-talk', 'transform', 'struggle',
                 'assist', 'copycat', 'metronome', 'me-first', 'nature-power', 'bide', 'shell-trap'}

# Cura (Heal Block impede).
HEALING_MOVES = {'recover', 'soft-boiled', 'milk-drink', 'slack-off', 'heal-order', 'roost',
                 'moonlight', 'morning-sun', 'synthesis', 'shore-up', 'rest', 'wish', 'swallow',
                 'life-dew', 'jungle-healing', 'lunar-blessing', 'strength-sap', 'heal-pulse',
                 'floral-healing', 'healing-wish', 'lunar-dance', 'purify', 'aqua-ring', 'ingrain'}

# Gravidade: não dá para usar estes golpes.
GRAVITY_BANNED = {'fly', 'bounce', 'sky-drop', 'high-jump-kick', 'jump-kick', 'magnet-rise',
                  'telekinesis', 'splash', 'flying-press', 'supercell-slam'}

# Golpes "reflexíveis" pelo Magic Coat (status contra o alvo). Os de categoria ailment,
# swagger, force-switch e os de status que baixam atributo do alvo entram automaticamente.
REFLECTABLE_EXTRA = {'leech-seed', 'taunt', 'torment', 'encore', 'mean-look', 'block',
                     'spider-web', 'embargo', 'heal-block', 'yawn', 'spikes', 'toxic-spikes',
                     'stealth-rock', 'sticky-web', 'defog', 'soak', 'telekinesis',
                     'trick-or-treat', 'forests-curse', 'tar-shot', 'toxic-thread', 'octolock'}
# Golpes de status em si mesmo que o Snatch rouba.
NOT_SNATCHABLE = CONSECUTIVE_PROTECT | {'sleep-talk', 'metronome', 'copycat', 'assist', 'baton-pass',
                                        'destiny-bond', 'grudge', 'snatch', 'magic-coat',
                                        'transform', 'splash', 'teleport', 'imprison', 'stockpile',
                                        'conversion', 'camouflage', 'power-trick', 'acupressure',
                                        'healing-wish', 'lunar-dance', 'memento', 'shed-tail',
                                        'fillet-away', 'tidy-up', 'laser-focus', 'focus-energy',
                                        'charge', 'rest', 'belly-drum', 'curse', 'no-retreat',
                                        'shell-smash', 'clangorous-soul', 'autotomize'}

# Golpes com tipo fixo diferente do da PokeAPI neste jogo (sem itens/formas):
# Judgment, Multi-Attack e Techno Blast viram Normal sem a placa/memória/disco.
TYPE_WITHOUT_ITEM = {'judgment': 'normal', 'multi-attack': 'normal', 'techno-blast': 'normal'}

# Golpes de clima e terreno (5 turnos, sem itens que estendem).
WEATHER_MOVES = {'sunny-day': 'sun', 'rain-dance': 'rain', 'sandstorm': 'sand', 'hail': 'hail',
                 'snowscape': 'snow',
                 'chilly-reception': 'snow'}   # Chilly Reception: neve + troca (só no PvP)
TERRAIN_MOVES = {'electric-terrain': 'electric', 'grassy-terrain': 'grassy',
                 'misty-terrain': 'misty', 'psychic-terrain': 'psychic'}
# Condições do próprio lado (turnos).
SIDE_MOVES = {'reflect': ('reflect', 5), 'light-screen': ('light_screen', 5),
              'aurora-veil': ('aurora_veil', 5), 'mist': ('mist', 5), 'safeguard': ('safeguard', 5),
              'tailwind': ('tailwind', 4), 'lucky-chant': ('lucky_chant', 5)}
# Armadilhas no lado do oponente (camadas máximas).
HAZARD_MOVES = {'spikes': ('spikes', 3), 'toxic-spikes': ('toxic_spikes', 2),
                'stealth-rock': ('stealth_rock', 1), 'sticky-web': ('sticky_web', 1)}
# Efeitos de campo inteiro com duração.
ROOM_MOVES = {'trick-room': 'trick_room', 'magic-room': 'magic_room', 'wonder-room': 'wonder_room',
              'gravity': 'gravity', 'mud-sport': 'mud_sport', 'water-sport': 'water_sport'}

# Golpes que dependem do terreno (Nature Power vira outro golpe; Secret Power e Camouflage mudam).
NATURE_POWER = {'': 'tri-attack', 'electric': 'thunderbolt', 'grassy': 'energy-ball',
                'misty': 'moonblast', 'psychic': 'psychic'}
CAMOUFLAGE_TYPE = {'': 'normal', 'electric': 'electric', 'grassy': 'grass', 'misty': 'fairy',
                   'psychic': 'psychic'}
# Secret Power: efeito secundário (30%) por terreno. Sem terreno = paralisia (padrão oficial).
SECRET_POWER = {'': ('ailment', 'paralysis'), 'electric': ('ailment', 'paralysis'),
                'grassy': ('ailment', 'sleep'), 'misty': ('stat', 'special-attack'),
                'psychic': ('stat', 'speed')}

# Hidden Power: ordem dos tipos da fórmula oficial.
HIDDEN_POWER_TYPES = ['fighting', 'flying', 'poison', 'ground', 'rock', 'bug', 'ghost', 'steel',
                      'fire', 'water', 'grass', 'electric', 'psychic', 'ice', 'dragon', 'dark']

# ---------- efeitos dos golpes da geração 9 (a PokeAPI não tem o "meta" deles) ----------
# Campos com o mesmo nome dos do BattleMove (ver combatant.py).
MOVE_OVERRIDES = {
    'aqua-cutter': {'crit_rate': 1},
    'ivy-cudgel': {'crit_rate': 1},
    'armor-cannon': {'effect_category': 'damage-raise', 'stat_chance': 100,
                     'stat_changes': [{'stat': 'defense', 'change': -1},
                                      {'stat': 'special-defense', 'change': -1}]},
    'headlong-rush': {'effect_category': 'damage-raise', 'stat_chance': 100,
                      'stat_changes': [{'stat': 'defense', 'change': -1},
                                       {'stat': 'special-defense', 'change': -1}]},
    'make-it-rain': {'effect_category': 'damage-raise', 'stat_chance': 100,
                     'stat_changes': [{'stat': 'special-attack', 'change': -1}]},
    'spin-out': {'effect_category': 'damage-raise', 'stat_chance': 100,
                 'stat_changes': [{'stat': 'speed', 'change': -2}]},
    'mystical-power': {'effect_category': 'damage-raise', 'stat_chance': 100,
                       'stat_changes': [{'stat': 'special-attack', 'change': 1}]},
    'psyshield-bash': {'effect_category': 'damage-raise', 'stat_chance': 100,
                       'stat_changes': [{'stat': 'defense', 'change': 1}]},
    'bleakwind-storm': {'effect_category': 'damage-lower', 'stat_chance': 30,
                        'stat_changes': [{'stat': 'speed', 'change': -1}]},
    'springtide-storm': {'effect_category': 'damage-lower', 'stat_chance': 30,
                         'stat_changes': [{'stat': 'attack', 'change': -1}]},
    'axe-kick': {'effect_category': 'damage-ailment', 'ailment': 'confusion', 'ailment_chance': 30},
    'barb-barrage': {'effect_category': 'damage-ailment', 'ailment': 'poison', 'ailment_chance': 50},
    'malignant-chain': {'effect_category': 'damage-ailment', 'ailment': 'toxic', 'ailment_chance': 50},
    'mortal-spin': {'effect_category': 'damage-ailment', 'ailment': 'poison', 'ailment_chance': 100},
    'sandsear-storm': {'effect_category': 'damage-ailment', 'ailment': 'burn', 'ailment_chance': 20},
    'wildbolt-storm': {'effect_category': 'damage-ailment', 'ailment': 'paralysis',
                       'ailment_chance': 20},
    'bitter-blade': {'effect_category': 'damage-heal', 'drain': 50},
    'wave-crash': {'drain': -33},
    'triple-dive': {'min_hits': 3, 'max_hits': 3},
    'twin-beam': {'min_hits': 2, 'max_hits': 2},
    'tachyon-cutter': {'min_hits': 2, 'max_hits': 2},
    'population-bomb': {'min_hits': 1, 'max_hits': 10},
    'shelter': {'effect_category': 'net-good-stats', 'target': 'user',
                'stat_changes': [{'stat': 'defense', 'change': 2}]},
    'take-heart': {'effect_category': 'net-good-stats', 'target': 'user',
                   'stat_changes': [{'stat': 'special-attack', 'change': 1},
                                    {'stat': 'special-defense', 'change': 1}]},
    'tidy-up': {'effect_category': 'net-good-stats', 'target': 'user',
                'stat_changes': [{'stat': 'attack', 'change': 1}, {'stat': 'speed', 'change': 1}]},
    'fillet-away': {'effect_category': 'net-good-stats', 'target': 'user',
                    'stat_changes': [{'stat': 'attack', 'change': 2},
                                     {'stat': 'special-attack', 'change': 2},
                                     {'stat': 'speed', 'change': 2}]},
    'lunar-blessing': {'effect_category': 'heal', 'target': 'user', 'healing': 25},
    'jungle-healing': {'target': 'user', 'healing': 25},
    'life-dew': {'target': 'user'},
    # Dados da PokeAPI que não batem com a regra oficial:
    'toxic': {'ailment': 'toxic'},                          # envenena GRAVEMENTE (dano crescente)
    'poison-fang': {'ailment': 'toxic'},                    # 50% de envenenar gravemente
    'secret-power': {'ailment': '', 'ailment_chance': 0},   # efeito depende do terreno
    'tri-attack': {'ailment': '', 'ailment_chance': 0},     # 20%: paralisa, queima ou congela
    'clangorous-soul': {'healing': 0},                      # custo de 1/3 do HP tratado à parte
    'gear-up': {'stat_changes': []}, 'magnetic-flux': {'stat_changes': []},   # precisam de habilidade
    'decorate': {'target': 'selected-pokemon'},
    'aromatic-mist': {'stat_changes': []},
}
