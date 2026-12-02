"""
Cria os 12 itens da loja e dá o kit inicial (200 moedas + 10 pokébolas comuns)
a quem já tinha conta antes da loja existir. Jogadores novos recebem o kit
pelo signal em shop/signals.py.
"""
from decimal import Decimal

from django.db import migrations

# ⚠ Migração já aplicada: mudar os valores abaixo NÃO muda o banco de quem já rodou o migrate.
#   Para mudar preço/bônus/usos, use o admin (/admin/) ou crie uma migração de dados nova.
RARIDADES = ['comum', 'incomum', 'raro', 'epico', 'lendario', 'mitico']
NOMES = ['Comum', 'Incomum', 'Rara', 'Épica', 'Lendária', 'Mítica']

POKEBOLA_PRECO = [20, 50, 120, 300, 800, 3000]
POKEBOLA_BONUS = ['1', '1.5', '2', '3', '4', None]   # None = captura garantida
POKELURE_PRECO = [150, 300, 600, 1200, 2500, 5000]
POKELURE_USOS = [100, 75, 50, 35, 25, 15]

KIT_MOEDAS = 200
KIT_POKEBOLAS = 10


def criar_catalogo_e_kit(apps, schema_editor):
    Item = apps.get_model('shop', 'Item')
    InventoryItem = apps.get_model('shop', 'InventoryItem')
    PerfilJogador = apps.get_model('jogadores', 'PerfilJogador')

    for i, raridade in enumerate(RARIDADES):
        bonus = POKEBOLA_BONUS[i]
        Item.objects.update_or_create(kind='pokebola', rarity=raridade, defaults={
            'name': f'Pokébola {NOMES[i]}',
            'description': 'Quanto mais rara, maior a chance de capturar o selvagem.',
            'price': POKEBOLA_PRECO[i],
            'catch_bonus': Decimal(bonus) if bonus else None,
            'guaranteed_catch': bonus is None,
        })
        Item.objects.update_or_create(kind='pokelure', rarity=raridade, defaults={
            'name': f'Pokelure {NOMES[i]}',
            'description': 'Atrai selvagens mais raros e com IVs melhores. Só uma ativa por vez.',
            'price': POKELURE_PRECO[i],
            'lure_uses': POKELURE_USOS[i],
        })

    pokebola_comum = Item.objects.get(kind='pokebola', rarity='comum')
    for perfil in PerfilJogador.objects.all():
        perfil.moedas += KIT_MOEDAS
        perfil.save(update_fields=['moedas'])
        entrada, _ = InventoryItem.objects.get_or_create(player=perfil, item=pokebola_comum)
        entrada.quantity += KIT_POKEBOLAS
        entrada.save(update_fields=['quantity'])


class Migration(migrations.Migration):

    dependencies = [
        ('shop', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(criar_catalogo_e_kit, migrations.RunPython.noop),
    ]
