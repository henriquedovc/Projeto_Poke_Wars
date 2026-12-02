"""
Itens do jogo e o inventário de cada jogador.

    Item           -> o catálogo: pokébolas e pokelures, uma de cada raridade, com preço.
                      Os 12 itens são criados pela migração shop/0002 (dá para mudar preço no admin).
    InventoryItem  -> quantos de cada item um jogador tem.

As moedas ficam no próprio PerfilJogador (campo moedas).
O que cada item FAZ (bônus de captura, usos da pokelure) já fica guardado aqui,
mas só passa a ser usado nas próximas fases (encontros selvagens e pokelures).
"""
from django.db import models

from jogadores.models import PerfilJogador
from pokedex.models import EspeciePokemon


class Item(models.Model):
    KIND_POKEBALL = 'pokebola'
    KIND_POKELURE = 'pokelure'
    KIND_CHOICES = [
        (KIND_POKEBALL, 'Pokébolas'),
        (KIND_POKELURE, 'Pokelures'),
    ]

    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    rarity = models.CharField(max_length=20, choices=EspeciePokemon.RARIDADE_CHOICES)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    price = models.PositiveIntegerField()   # em moedas

    # Pokébola: multiplica a chance de captura (1.0 = normal). guaranteed_catch = captura sempre.
    catch_bonus = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    guaranteed_catch = models.BooleanField(default=False)
    # Pokelure: quantos encontros (rolagens) ela dura
    lure_uses = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        unique_together = ('kind', 'rarity')
        ordering = ['kind', 'price']

    def __str__(self):
        return self.name

    @property
    def effect_label(self):
        """Frase curta do efeito, para a loja."""
        if self.kind == self.KIND_POKEBALL:
            if self.guaranteed_catch:
                return 'Captura garantida'
            bonus = f'{self.catch_bonus.normalize():f}'.replace('.', ',') if self.catch_bonus else '1'
            return f'Chance de captura ×{bonus}'
        return f'Dura {self.lure_uses} encontros'


class InventoryItem(models.Model):
    player = models.ForeignKey(PerfilJogador, on_delete=models.CASCADE, related_name='inventory')
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='+')
    quantity = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ('player', 'item')

    def __str__(self):
        return f'{self.player} - {self.item} x{self.quantity}'


class PlayerLure(models.Model):
    """
    A pokelure ativa de um jogador (fase 5). Uma linha por jogador, criada na primeira ativação.
        item            -> a pokelure ativa agora (vazio = nenhuma)
        uses_left       -> quantos encontros selvagens ela ainda dura
        cooldown_until  -> depois de perder com pokelure ativa, só pode ativar outra após esse horário
    Regras em shop/lures.py.
    """
    player = models.OneToOneField(PerfilJogador, on_delete=models.CASCADE, related_name='lure')
    item = models.ForeignKey(Item, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    uses_left = models.PositiveSmallIntegerField(default=0)
    cooldown_until = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        if self.is_active:
            return f'{self.player} - {self.item} ({self.uses_left} usos)'
        return f'{self.player} - sem pokelure'

    @property
    def is_active(self):
        return self.item_id is not None and self.uses_left > 0
