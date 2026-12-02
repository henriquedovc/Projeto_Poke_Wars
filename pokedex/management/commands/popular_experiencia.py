"""
Comando: python manage.py popular_experiencia [--sobrescrever]

⚠ Quem roda é o usuário, no terminal com o venv ativo (busca dados na PokeAPI pela internet e
  demora). Comando novo de popular: siga o estilo deste e avise o usuário qual comando rodar.
Rodar depois do popular_pokedex. Sem ele, battles/experience.py usa uma estimativa de XP base.
"""
from django.core.management.base import BaseCommand
from pokedex.models import EspeciePokemon
from pokedex.pokeapi_client import buscar_pokemon


class Command(BaseCommand):
    help = "Popula o campo experiencia_base (XP que a espécie dá ao ser derrotada) a partir da PokeAPI"

    def add_arguments(self, parser):
        parser.add_argument(
            '--sobrescrever',
            action='store_true',
            help='Busca de novo mesmo nas espécies que já têm experiencia_base'
        )

    def handle(self, *args, **opcoes):
        especies = EspeciePokemon.objects.order_by('pokeapi_id')
        if not opcoes['sobrescrever']:
            especies = especies.filter(experiencia_base__isnull=True)
        total = especies.count()
        falhas = []

        for indice, especie in enumerate(especies, start=1):
            try:
                dados_pokemon = buscar_pokemon(especie.pokeapi_id)
                experiencia_base = dados_pokemon.get('base_experience')

                if not experiencia_base:
                    raise ValueError("a PokeAPI não tem base_experience para essa espécie")

                especie.experiencia_base = experiencia_base
                especie.save(update_fields=['experiencia_base'])

                self.stdout.write(self.style.SUCCESS(
                    f"[{indice}/{total}] {especie.nome}: {experiencia_base} de XP base."
                ))

            except Exception as erro:
                falhas.append(especie.pokeapi_id)
                self.stdout.write(self.style.ERROR(f"[{indice}/{total}] {especie.nome} falhou: {erro}"))
                continue

        if falhas:
            self.stdout.write(self.style.WARNING(f"\nEspécies (pokeapi_id) que falharam: {falhas}"))
        else:
            self.stdout.write(self.style.SUCCESS("\nImportação de XP base concluída sem falhas."))
