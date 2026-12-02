# Migração de dados (não muda a estrutura das tabelas, só os valores).
# O comando popular_movimentos salvava a categoria do golpe em inglês, como vinha
# da PokeAPI ('physical' / 'special'). O model espera 'fisico' / 'especial'.
# Esta migração corrige os golpes que já estão no banco.

from django.db import migrations

INGLES_PARA_PORTUGUES = {
    'physical': 'fisico',
    'special': 'especial',
}


def corrigir_categorias(apps, schema_editor):
    Move = apps.get_model('pokedex', 'Move')
    for valor_antigo, valor_novo in INGLES_PARA_PORTUGUES.items():
        Move.objects.filter(categoria=valor_antigo).update(categoria=valor_novo)


def desfazer(apps, schema_editor):
    Move = apps.get_model('pokedex', 'Move')
    for valor_antigo, valor_novo in INGLES_PARA_PORTUGUES.items():
        Move.objects.filter(categoria=valor_novo).update(categoria=valor_antigo)


class Migration(migrations.Migration):

    dependencies = [
        ('pokedex', '0003_move_pokemoncapturado_movimentos_atuais_and_more'),
    ]

    operations = [
        migrations.RunPython(corrigir_categorias, desfazer),
    ]
