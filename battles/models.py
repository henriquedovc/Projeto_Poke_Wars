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
    ou 'switch' (o pokemon do jogador desmaiou e o próximo da equipe entrou; attacker = quem entrou).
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

    class Meta:
        ordering = ['turn', 'order']

    def __str__(self):
        return f"T{self.turn}: {self.move_name} causou {self.damage}"
