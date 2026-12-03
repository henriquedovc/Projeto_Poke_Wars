"""
Batalhas salvas no banco.

Por que no banco e não na sessão: a batalha é por turnos via HTTP, então o estado
(HP, turno atual, golpe escolhido) precisa sobreviver entre um clique e outro.
Salvando aqui, a batalha continua se o jogador fechar a aba, e o mesmo formato
serve para batalhas entre jogadores no futuro (cada jogador escolhe o golpe
na própria tela, e o turno só é resolvido quando todo mundo escolheu).

Estrutura:
    Battle             -> a batalha em si (modo, situação, turno, lado vencedor)
    BattleParticipant  -> cada pokemon na batalha: lado 1 ou 2, dono (ou nenhum,
                          se for selvagem/IA), HP atual e o golpe escolhido no turno
    BattleAction       -> histórico: um registro por golpe usado em cada turno
"""
from django.db import models

from jogadores.models import PerfilJogador
from pokedex.models import EspeciePokemon, Move, PokemonCapturado
from shop.models import Item


class Battle(models.Model):
    MODE_CHOICES = [
        ('wild', 'Selvagem'),
        ('pvp', 'Jogador x Jogador'),
    ]
    STATUS_CHOICES = [
        ('active', 'Em andamento'),
        ('finished', 'Finalizada'),
        ('fled', 'Fugiu'),
        ('captured', 'Capturado'),
        ('ended', 'Encerrada'),   # sem vencedor: Roar/Whirlwind, o selvagem fugiu (Teleport)...
    ]

    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='wild')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='active')
    turn = models.PositiveIntegerField(default=1)            # turno que está sendo jogado agora
    winner_side = models.PositiveSmallIntegerField(null=True, blank=True)  # 1, 2 ou vazio
    # Pokemon que o jogador capturou com pokébola (status 'captured')
    caught_pokemon = models.ForeignKey(PokemonCapturado, on_delete=models.SET_NULL,
                                       null=True, blank=True, related_name='+')
    # Pokelure que estava ativa quando este selvagem apareceu (fase 5; vazio = nenhuma)
    lure = models.ForeignKey(Item, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    # Campo da batalha: clima, terreno, Trick Room, telas e armadilhas de cada lado (battles/field.py)
    field = models.JSONField(default=dict, blank=True)

    # ---------- PvP (battles/pvp.py) ----------
    # Moedas que CADA jogador apostou (já descontadas no começo). Vencedor leva 2x; empate devolve.
    wager = models.PositiveIntegerField(default=0)
    # Prazo para os dois escolherem a ação do turno. Passou e só um escolheu: ele pode pedir W.O.
    turn_deadline = models.DateTimeField(null=True, blank=True)
    # Lados que precisam escolher quem entra (o pokemon deles desmaiou). Ex.: [2]
    pending_switch = models.JSONField(default=list, blank=True)
    # Como terminou ('' = normal): 'forfeit' (desistiu), 'timeout' (W.O.) ou 'draw' (empate)
    end_reason = models.CharField(max_length=10, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Batalha #{self.pk} ({self.get_mode_display()}, {self.get_status_display()})"


class BattleParticipant(models.Model):
    """
    Um pokemon dentro da batalha.
    - Pokemon do jogador: preenche player + captured_pokemon.
    - Pokemon selvagem: player e captured_pokemon ficam vazios; usa species + level + ivs.
    position: ordem de entrada no lado (1 = começou a batalha, 2 = entrou quando o 1 desmaiou...).
    active: é quem está em campo agora. Quando o pokemon do jogador desmaia, ele fica
    active=False e o próximo da equipe entra como um participante novo (fase 4).
    """
    battle = models.ForeignKey(Battle, on_delete=models.CASCADE, related_name='participants')
    side = models.PositiveSmallIntegerField()                 # 1 ou 2
    position = models.PositiveSmallIntegerField(default=1)

    player = models.ForeignKey(PerfilJogador, on_delete=models.CASCADE,
                               null=True, blank=True, related_name='battle_participations')
    captured_pokemon = models.ForeignKey(PokemonCapturado, on_delete=models.SET_NULL,
                                         null=True, blank=True)

    species = models.ForeignKey(EspeciePokemon, on_delete=models.CASCADE)
    level = models.PositiveSmallIntegerField()
    ivs = models.JSONField(default=dict)   # mesmas chaves do PokemonCapturado: iv_hp, iv_ataque...

    current_hp = models.PositiveIntegerField()
    active = models.BooleanField(default=True)   # em campo agora (ver docstring)

    # Estado que muda durante a batalha (ver battles/damage.py)
    stat_stages = models.JSONField(default=dict, blank=True)   # {'attack': 1, 'defense': -1, ...}
    status = models.CharField(max_length=20, blank=True, default='')   # 'paralysis', 'burn', 'poison', 'sleep', 'freeze'
    sleep_turns = models.PositiveSmallIntegerField(default=0)
    pp_used = models.JSONField(default=dict, blank=True)       # {'<id do Move>': PP gastos}
    # Efeitos que duram enquanto está em campo: confusão, Leech Seed, golpe carregando,
    # Substitute, Encore... (chaves em battles/volatile.py)
    volatile = models.JSONField(default=dict, blank=True)

    # Preenchidos quando a batalha termina (só para pokemons de jogadores)
    xp_gained = models.PositiveIntegerField(default=0)
    level_before = models.PositiveSmallIntegerField(null=True, blank=True)
    level_after = models.PositiveSmallIntegerField(null=True, blank=True)
    # Moedas ganhas ao vencer um selvagem (regra em shop/economy.py -> battle_coins)
    coins_gained = models.PositiveIntegerField(default=0)
    # Evolução no fim da batalha: lista de passos de pokedex/evolution.py -> evoluir()
    # (vazia = não evoluiu). Guardada pronta porque a tela mostra a animação a partir dela.
    evolution = models.JSONField(default=list, blank=True)
    chosen_move = models.ForeignKey(Move, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name='+')
    # ---------- PvP ----------
    # entered: já entrou em campo nesta batalha (só quem entrou ganha XP). No PvP a equipe inteira
    # é criada no começo (fica no banco com active=False até entrar).
    entered = models.BooleanField(default=True)
    # has_chosen: o jogador já mandou a ação deste turno (golpe OU troca). Só o PvP usa.
    has_chosen = models.BooleanField(default=False)
    # Troca escolhida como ação do turno (outro participante do mesmo lado). Vazio = golpe.
    chosen_switch = models.ForeignKey('self', on_delete=models.SET_NULL,
                                      null=True, blank=True, related_name='+')

    class Meta:
        unique_together = ('battle', 'side', 'position')

    @property
    def is_ai(self):
        """Sem dono = controlado pelo computador (pokemon selvagem)."""
        return self.player_id is None

    def __str__(self):
        return f"Lado {self.side}: {self.species.nome} Nv.{self.level} ({self.current_hp} HP)"


class BattleAction(models.Model):
    """
    Uma ação do turno, na ordem em que aconteceu. Serve de histórico/log.
    kind: 'move' (usou um golpe), 'cant_move' (dormindo, paralisado...),
    'info' (acordou, descongelou), 'residual' (dano de queimadura/veneno no fim do turno)
    'capture' (jogou pokébola: hit=True quando capturou; move_name = nome da pokébola)
    ou 'switch' (o pokemon do jogador desmaiou e o próximo da equipe entrou; attacker = quem entrou;
    no PvP também troca voluntária, Roar, U-turn...).
    """
    KIND_CHOICES = [
        ('move', 'Golpe'),
        ('cant_move', 'Não conseguiu agir'),
        ('info', 'Aviso (acordou, descongelou)'),
        ('residual', 'Dano no fim do turno'),
        ('capture', 'Jogou uma pokébola'),
        ('switch', 'Próximo da equipe entrou'),
    ]
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default='move')
    battle = models.ForeignKey(Battle, on_delete=models.CASCADE, related_name='actions')
    turn = models.PositiveIntegerField()
    order = models.PositiveSmallIntegerField()   # 1 = agiu primeiro no turno
    attacker = models.ForeignKey(BattleParticipant, on_delete=models.CASCADE, related_name='+')
    target = models.ForeignKey(BattleParticipant, on_delete=models.CASCADE, related_name='+')
    move = models.ForeignKey(Move, on_delete=models.SET_NULL, null=True, blank=True)
    move_name = models.CharField(max_length=100)   # guarda o nome mesmo se for Struggle (sem Move no banco)

    hit = models.BooleanField()
    damage = models.PositiveIntegerField(default=0)
    critical = models.BooleanField(default=False)
    effectiveness = models.FloatField(default=1.0)
    target_hp_after = models.PositiveIntegerField()
    messages = models.JSONField(default=list, blank=True)   # frases extras: "foi paralisado!", "o ataque diminuiu!"...
    hp_before = models.JSONField(default=list, blank=True)  # [HP lado 1, HP lado 2] antes da ação (para a animação)
    hp_after = models.JSONField(default=list, blank=True)   # [HP lado 1, HP lado 2] depois da ação
    # 'switch' no PvP: quem saiu de campo (a animação troca o sprite dele pelo de quem entrou)
    switched_out = models.ForeignKey(BattleParticipant, on_delete=models.CASCADE,
                                     null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['turn', 'order']

    def __str__(self):
        return f"T{self.turn}: {self.move_name} causou {self.damage}"


# ---------- auto-batalha (fase 6, regras em battles/auto.py) ----------

def _default_stop_species():
    return ['lendario', 'mitico']


class AutoBattleSettings(models.Model):
    """
    Configuração da auto-batalha de cada jogador (uma linha por jogador, criada na primeira visita).
    Usa as mesmas raridades dos filtros do site (raridade da espécie e raridade geral dos IVs).
        stop_species / stop_iv       -> raridades do selvagem que PARAM a auto-batalha
                                        (o jogador luta essa batalha no manual)
        capture_species / capture_iv -> {raridade do selvagem: raridade da pokébola}: depois de
                                        enfraquecer o selvagem, a auto-batalha joga essa pokébola
        encounters                   -> quantos encontros cada auto-batalha faz (1 a 20)
    """
    player = models.OneToOneField(PerfilJogador, on_delete=models.CASCADE, related_name='auto_settings')
    stop_species = models.JSONField(default=_default_stop_species, blank=True)
    stop_iv = models.JSONField(default=list, blank=True)
    capture_species = models.JSONField(default=dict, blank=True)
    capture_iv = models.JSONField(default=dict, blank=True)
    encounters = models.PositiveSmallIntegerField(default=10)

    def __str__(self):
        return f'Auto-batalha de {self.player}'


class AutoBattleRun(models.Model):
    """
    Uma rodada de auto-batalha: vários encontros seguidos, para mostrar o resumo depois.
    results = um dicionário por encontro (ver battles/auto.py -> _summary).
    stop_reason: 'done' (fez todos), 'stop_rule' (apareceu uma raridade que para),
    'team_fainted' (a equipe desmaiou) ou 'no_wild' (Pokédex vazia).
    """
    STOP_REASONS = [
        ('done', 'Fez todos os encontros'),
        ('stop_rule', 'Parou para você lutar'),
        ('team_fainted', 'Equipe desmaiada'),
        ('no_wild', 'Sem selvagens'),
    ]
    player = models.ForeignKey(PerfilJogador, on_delete=models.CASCADE, related_name='auto_runs')
    created_at = models.DateTimeField(auto_now_add=True)
    requested = models.PositiveSmallIntegerField()
    results = models.JSONField(default=list, blank=True)
    stop_reason = models.CharField(max_length=20, choices=STOP_REASONS, default='done')
    # Batalha que ficou aberta para o jogador lutar no manual (stop_reason 'stop_rule')
    stopped_battle = models.ForeignKey(Battle, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Auto-batalha #{self.pk} de {self.player} ({len(self.results)} encontros)'

    @property
    def totals(self):
        """Somatório para o topo do resumo."""
        totals = {'won': 0, 'lost': 0, 'captured': 0, 'fled': 0, 'coins': 0, 'xp': 0, 'balls': 0}
        for result in self.results:
            if result['outcome'] in totals:
                totals[result['outcome']] += 1
            totals['coins'] += result.get('coins', 0)
            totals['xp'] += result.get('xp', 0)
            totals['balls'] += len(result.get('balls', []))
        return totals


# ---------- PvP: desafios (regras em battles/pvp.py) ----------

class PvpChallenge(models.Model):
    """
    Desafio de um jogador para outro. O desafiado aceita (cria a Battle 'pvp') ou recusa.
    wager = moedas que cada um aposta (0 = amistoso). Ninguém paga nada até o aceite.
    Desafio pendente expira sozinho depois de pvp.CHALLENGE_MINUTES.
    """
    STATUS_CHOICES = [
        ('pending', 'Aguardando resposta'),
        ('accepted', 'Aceito'),
        ('declined', 'Recusado'),
        ('cancelled', 'Cancelado'),
        ('expired', 'Expirado'),
    ]
    challenger = models.ForeignKey(PerfilJogador, on_delete=models.CASCADE, related_name='pvp_sent')
    opponent = models.ForeignKey(PerfilJogador, on_delete=models.CASCADE, related_name='pvp_received')
    wager = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    battle = models.ForeignKey(Battle, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.challenger} desafiou {self.opponent} ({self.get_status_display()})'
