"""
Comando: python manage.py popular_evolucoes

⚠ Quem roda é o usuário, no terminal com o venv ativo (busca dados na PokeAPI pela internet e
  demora). Comando novo de popular: siga o estilo deste e avise o usuário qual comando rodar.
Rodar depois do popular_pokedex. Sem ele, nenhum pokémon evolui.
"""
from django.core.management.base import BaseCommand
from pokedex.models import EspeciePokemon, Evolucao
from pokedex.pokeapi_client import buscar_cadeia_evolucao, extrair_evolucoes, listar_cadeias_evolucao


class Command(BaseCommand):
    help = "Popula as evoluções (model Evolucao) a partir das cadeias de evolução da PokeAPI"

    def handle(self, *args, **opcoes):
        # pokeapi_id -> EspeciePokemon, para não consultar o banco a cada seta da cadeia
        especies = {especie.pokeapi_id: especie for especie in EspeciePokemon.objects.all()}
        urls = listar_cadeias_evolucao()
        total = len(urls)
        falhas = []
        criadas = atualizadas = 0

        for indice, url in enumerate(urls, start=1):
            try:
                cadeia = buscar_cadeia_evolucao(url)
                evolucoes = extrair_evolucoes(cadeia)
                nomes = []

                for dados in evolucoes:
                    origem = especies.get(dados['origem'])
                    destino = especies.get(dados['destino'])
                    if not origem or not destino:
                        continue   # espécie que não está no banco (não deveria acontecer até a 9ª geração)

                    _, criada = Evolucao.objects.update_or_create(
                        especie_origem=origem,
                        especie_destino=destino,
                        defaults={
                            'gatilho': dados['gatilho'],
                            'nivel_minimo': dados['nivel_minimo'],
                            'item': dados['item'],
                            'condicoes': dados['condicoes'],
                        },
                    )
                    criadas += criada
                    atualizadas += not criada
                    nomes.append(f"{origem.nome}->{destino.nome}")

                if nomes:
                    self.stdout.write(self.style.SUCCESS(f"[{indice}/{total}] {', '.join(nomes)}"))
                else:
                    self.stdout.write(f"[{indice}/{total}] cadeia sem evoluções (pokémon que não evolui).")

            except Exception as erro:
                falhas.append(url)
                self.stdout.write(self.style.ERROR(f"[{indice}/{total}] {url} falhou: {erro}"))
                continue

        self.stdout.write(f"\nEvoluções criadas: {criadas} · atualizadas: {atualizadas}")
        if falhas:
            self.stdout.write(self.style.WARNING(f"Cadeias que falharam (rode o comando de novo): {falhas}"))
        else:
            self.stdout.write(self.style.SUCCESS("Importação de evoluções concluída sem falhas."))
