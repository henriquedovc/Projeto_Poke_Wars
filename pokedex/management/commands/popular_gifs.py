"""
Comando: python manage.py popular_gifs [--sobrescrever]

⚠ Quem roda é o usuário, no terminal com o venv ativo (busca dados na PokeAPI pela internet e
  demora). Comando novo de popular: siga o estilo deste e avise o usuário qual comando rodar.
Rodar depois do popular_pokedex. Preenche gif_frente_url e gif_costas_url com os GIFs animados
do Pokémon Showdown que a PokeAPI expõe em sprites.other.showdown (cobrem até a Gen 9, com
algumas falhas). Sem ele (ou quando a PokeAPI não tem GIF), o site continua usando o PNG
estático de sprite_url: veja as properties EspeciePokemon.sprite / sprite_costas.
Escolha: só Showdown (e não os GIFs de Black/White até o #649) para todas as gerações terem o
mesmo estilo de animação.
"""
from django.core.management.base import BaseCommand
from pokedex.models import EspeciePokemon
from pokedex.pokeapi_client import buscar_pokemon


class Command(BaseCommand):
    help = "Popula os GIFs animados (frente e costas, Pokémon Showdown) de cada espécie"

    def add_arguments(self, parser):
        parser.add_argument(
            '--sobrescrever',
            action='store_true',
            help='Busca de novo mesmo nas espécies que já têm GIF de frente'
        )

    def handle(self, *args, **opcoes):
        especies = EspeciePokemon.objects.order_by('pokeapi_id')
        if not opcoes['sobrescrever']:
            especies = especies.filter(gif_frente_url__isnull=True)
        total = especies.count()
        falhas = []
        sem_gif = []

        for indice, especie in enumerate(especies, start=1):
            try:
                dados_pokemon = buscar_pokemon(especie.pokeapi_id)
                showdown = (dados_pokemon.get('sprites') or {}).get('other', {}).get('showdown') or {}
                frente = showdown.get('front_default')
                costas = showdown.get('back_default')

                # Sem GIF de frente: deixa vazio (o site usa o PNG). Rodar de novo tenta outra vez,
                # já que o filtro acima pega quem ainda está sem gif_frente_url.
                if not frente:
                    sem_gif.append(especie.pokeapi_id)
                    self.stdout.write(self.style.WARNING(
                        f"[{indice}/{total}] {especie.nome}: a PokeAPI não tem GIF (fica o PNG)."
                    ))
                    continue

                especie.gif_frente_url = frente
                especie.gif_costas_url = costas   # pode vir None: a batalha usa o de frente espelhado
                especie.save(update_fields=['gif_frente_url', 'gif_costas_url'])

                self.stdout.write(self.style.SUCCESS(
                    f"[{indice}/{total}] {especie.nome}: GIF de frente"
                    f"{' e de costas' if costas else ' (sem costas)'}."
                ))

            except Exception as erro:
                falhas.append(especie.pokeapi_id)
                self.stdout.write(self.style.ERROR(f"[{indice}/{total}] {especie.nome} falhou: {erro}"))
                continue

        if sem_gif:
            self.stdout.write(self.style.WARNING(f"\nEspécies sem GIF na PokeAPI (pokeapi_id): {sem_gif}"))
        if falhas:
            self.stdout.write(self.style.WARNING(f"\nEspécies (pokeapi_id) que falharam: {falhas}"))
        else:
            self.stdout.write(self.style.SUCCESS("\nImportação dos GIFs concluída sem falhas."))
