"""
Pokémon inicial obrigatório (fase 2).
Jogadores que já têm pokémon não escolhem inicial: ficam marcados como "já escolheu".
"""
from django.db import migrations, models


def marcar_quem_ja_tem_pokemon(apps, schema_editor):
    PerfilJogador = apps.get_model('jogadores', 'PerfilJogador')
    PerfilJogador.objects.filter(pokemons__isnull=False).distinct().update(inicial_escolhido=True)


class Migration(migrations.Migration):

    dependencies = [
        ('jogadores', '0002_perfiljogador_moedas'),
        ('pokedex', '0008_evolucao'),
    ]

    operations = [
        migrations.AddField(
            model_name='perfiljogador',
            name='inicial_escolhido',
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(marcar_quem_ja_tem_pokemon, migrations.RunPython.noop),
    ]
