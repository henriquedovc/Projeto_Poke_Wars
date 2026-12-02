from django.db.models.signals import post_save
from django.dispatch import receiver

from jogadores.models import PerfilJogador

from .economy import grant_starting_kit


@receiver(post_save, sender=PerfilJogador)
def give_starting_kit(sender, instance, created, raw=False, **kwargs):
    """Todo perfil novo começa com as moedas e pokébolas iniciais."""
    if created and not raw:
        grant_starting_kit(instance)
