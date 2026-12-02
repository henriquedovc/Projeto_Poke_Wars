from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('jogadores', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='perfiljogador',
            name='moedas',
            field=models.PositiveIntegerField(default=0),
        ),
    ]
