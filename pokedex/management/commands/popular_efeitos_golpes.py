"""
Comando: python manage.py popular_efeitos_golpes [--sobrescrever]

⚠ Quem roda é o usuário, no terminal com o venv ativo (busca dados na PokeAPI pela internet e
  demora). Comando novo de popular: siga o estilo deste e avise o usuário qual comando rodar.
Rodar depois do popular_movimentos (precisa dos golpes no banco).
"""
from django.core.management.base import BaseCommand
from pokedex.models import Move
from pokedex.pokeapi_client import buscar_movimento


class Command(BaseCommand):
    help = "Popula os efeitos dos golpes (status, mudança de atributo, dreno, cura etc.) a partir da PokeAPI"

    def add_arguments(self, parser):
        parser.add_argument(
            '--sobrescrever',
            action='store_true',
            help='Busca de novo mesmo nos golpes que já tiveram os efeitos importados'
        )

    def handle(self, *args, **opcoes):
        golpes = Move.objects.order_by('pokeapi_id')
        if not opcoes['sobrescrever']:
            golpes = golpes.filter(efeitos_importados=False)
        total = golpes.count()
        falhas = []

        for indice, golpe in enumerate(golpes, start=1):
            try:
                dados_golpe = buscar_movimento(golpe.pokeapi_id)
                meta = dados_golpe.get('meta') or {}

                golpe.alvo = (dados_golpe.get('target') or {}).get('name', '')
                golpe.categoria_efeito = (meta.get('category') or {}).get('name', '')
                golpe.efeito_status = (meta.get('ailment') or {}).get('name', '')
                golpe.chance_status = meta.get('ailment_chance') or 0
                golpe.mudancas_atributo = [
                    {'stat': mudanca['stat']['name'], 'change': mudanca['change']}
                    for mudanca in dados_golpe.get('stat_changes') or []
                ]
                golpe.chance_atributo = meta.get('stat_chance') or 0
                golpe.dreno = meta.get('drain') or 0
                golpe.cura = meta.get('healing') or 0
                golpe.chance_recuo = meta.get('flinch_chance') or 0
                golpe.taxa_critico = meta.get('crit_rate') or 0
                golpe.min_golpes = meta.get('min_hits')
                golpe.max_golpes = meta.get('max_hits')
                golpe.efeitos_importados = True
                golpe.save()

                self.stdout.write(self.style.SUCCESS(
                    f"[{indice}/{total}] {golpe.nome}: {golpe.categoria_efeito or 'sem efeito extra'}"
                ))

            except Exception as erro:
                falhas.append(golpe.pokeapi_id)
                self.stdout.write(self.style.ERROR(f"[{indice}/{total}] {golpe.nome} falhou: {erro}"))
                continue

        if falhas:
            self.stdout.write(self.style.WARNING(f"\nGolpes (pokeapi_id) que falharam: {falhas}"))
        else:
            self.stdout.write(self.style.SUCCESS("\nImportação dos efeitos dos golpes concluída sem falhas."))
