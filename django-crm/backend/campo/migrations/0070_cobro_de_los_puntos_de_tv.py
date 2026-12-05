from django.db import migrations, models


#  LO ADICIONAL DE TV SE COBRA SOLO  --  01/12/2026
#
#  El usuario: «que calcule automatico los gastos adicionales como puntos de tv
#  y metraje extra de cable coaxial». La tarifa es de cada empresa, por tipo de
#  trabajo, junto a la cuenta del material. Los dos precios nacen en 0: ningun
#  tipo de trabajo existente empieza a cobrar nada por esta migracion.
class Migration(migrations.Migration):

    dependencies = [
        ('campo', '0069_alta_cedula_aceptada'),
    ]

    operations = [
        migrations.AddField(
            model_name='puntosdetv',
            name='cobro_etiqueta',
            field=models.CharField(blank=True, default='Adicional', max_length=40),
        ),
        migrations.AddField(
            model_name='puntosdetv',
            name='puntos_incluidos',
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='puntosdetv',
            name='precio_punto_adicional',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12),
        ),
        migrations.AddField(
            model_name='puntosdetv',
            name='metros_incluidos',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=8),
        ),
        migrations.AddField(
            model_name='puntosdetv',
            name='precio_metro_adicional',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12),
        ),
    ]
