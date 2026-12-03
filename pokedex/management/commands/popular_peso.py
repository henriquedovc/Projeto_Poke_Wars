"""
Comando: python manage.py popular_peso [--sobrescrever]

⚠ Quem roda é o usuário, no terminal com o venv ativo (busca dados na PokeAPI pela internet e
  demora). Comando novo de popular: siga o estilo deste e avise o usuário qual comando rodar.
Rodar depois do popular_pokedex. Sem ele, os golpes que dependem de peso (Low Kick, Grass Knot,
Heavy Slam, Heat Crash) usam poder 60 e o Sky Drop não confere o limite de 200 kg
(ver battles/variable_power.py).
"""
from django.core.management.base import BaseCommand
from pokedex.models import EspeciePokemon
from pokedex.pokeapi_client import buscar_pokemon


class Command(BaseCommand):
    help = "Popula o campo peso (em hectogramas, como na PokeAPI) de cada espécie"

    def add_arguments(self, parser):
        parser.add_argument(
            '--sobrescrever',
            action='store_true',
            help='Busca de novo mesmo nas espécies que já têm peso'
        )

    def handle(self, *args, **opcoes):
        especies = EspeciePokemon.objects.order_by('pokeapi_id')
        if not opcoes['sobrescrever']:
            especies = especies.filter(peso__isnull=True)
        total = especies.count()
        falhas = []

        for indice, especie in enumerate(especies, start=1):
            try:
                dados_pokemon = buscar_pokemon(especie.pokeapi_id)
                peso = dados_pokemon.get('weight')

                if not peso:
                    raise ValueError("a PokeAPI não tem weight para essa espécie")

                especie.peso = peso
                especie.save(update_fields=['peso'])

                self.stdout.write(self.style.SUCCESS(
                    f"[{indice}/{total}] {especie.nome}: {peso / 10:.1f} kg."
                ))

            except Exception as erro:
                falhas.append(especie.pokeapi_id)
                self.stdout.write(self.style.ERROR(f"[{indice}/{total}] {especie.nome} falhou: {erro}"))
                continue

        if falhas:
            self.stdout.write(self.style.WARNING(f"\nEspécies (pokeapi_id) que falharam: {falhas}"))
        else:
            self.stdout.write(self.style.SUCCESS("\nImportação dos pesos concluída sem falhas."))
