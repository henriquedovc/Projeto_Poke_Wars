from django.apps import AppConfig


class ShopConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'shop'
    verbose_name = 'Loja e inventário'

    def ready(self):
        from . import signals  # noqa: F401  (registra o kit inicial dos jogadores novos)
