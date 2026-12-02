"""
Comando: python manage.py popular_cries [--sobrescrever]

⚠ Quem roda é o usuário, no terminal com o venv ativo (busca dados na PokeAPI pela internet e
  demora). Comando novo de popular: siga o estilo deste e avise o usuário qual comando rodar.
Rodar depois do popular_pokedex.
"""
from django.core.management.base import BaseCommand
from pokedex.models import EspeciePokemon
from pokedex.pokeapi_client import buscar_pokemon, extrair_cry


class Command(BaseCommand):
    help = "Popula o campo cry_url (áudio do grito) de cada EspeciePokemon a partir da PokeAPI"

    def add_arguments(self, parser):
        parser.add_argument(
            '--sobrescrever',
            action='store_true',
            help='Busca de novo mesmo nas espécies que já têm cry_url'
        )

    def handle(self, *args, **opcoes):
        especies = EspeciePokemon.objects.order_by('pokeapi_id')
        if not opcoes['sobrescrever']:
            especies = especies.filter(cry_url__isnull=True)
        total = especies.count()
        falhas = []

        for indice, especie in enumerate(especies, start=1):
            try:
                dados_pokemon = buscar_pokemon(especie.pokeapi_id)
                cry_url = extrair_cry(dados_pokemon)

                if not cry_url:
                    raise ValueError("a PokeAPI não tem cry para essa espécie")

                especie.cry_url = cry_url
                especie.save(update_fields=['cry_url'])

                self.stdout.write(self.style.SUCCESS(f"[{indice}/{total}] {especie.nome}: cry salvo."))

            except Exception as erro:
                falhas.append(especie.pokeapi_id)
                self.stdout.write(self.style.ERROR(f"[{indice}/{total}] {especie.nome} falhou: {erro}"))
                continue

        if falhas:
            self.stdout.write(self.style.WARNING(f"\nEspécies (pokeapi_id) que falharam: {falhas}"))
        else:
            self.stdout.write(self.style.SUCCESS("\nImportação de cries concluída sem falhas."))
