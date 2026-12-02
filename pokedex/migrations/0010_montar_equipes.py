"""
Equipe (fase 4): jogadores que já tinham pokémon ganham uma equipe pronta com os
6 de maior nível (empate: o capturado primeiro). Dá para mudar depois na página da equipe.
"""
from django.db import migrations

TEAM_SIZE = 6


def montar_equipes(apps, schema_editor):
    PokemonCapturado = apps.get_model('pokedex', 'PokemonCapturado')
    jogadores = (PokemonCapturado.objects.filter(posicao_equipe__isnull=True)
                 .values_list('jogador_id', flat=True).distinct())
    for jogador_id in list(jogadores):
        if PokemonCapturado.objects.filter(jogador_id=jogador_id, posicao_equipe__isnull=False).exists():
            continue   # já tem equipe
        melhores = (PokemonCapturado.objects.filter(jogador_id=jogador_id)
                    .order_by('-nivel', 'data_captura', 'pk')[:TEAM_SIZE])
        for posicao, pokemon in enumerate(melhores, start=1):
            PokemonCapturado.objects.filter(pk=pokemon.pk).update(posicao_equipe=posicao)


class Migration(migrations.Migration):

    dependencies = [
        ('pokedex', '0009_equipe_desmaio'),
    ]

    operations = [
        migrations.RunPython(montar_equipes, migrations.RunPython.noop),
    ]
