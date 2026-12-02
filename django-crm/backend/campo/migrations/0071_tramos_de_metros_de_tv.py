from django.db import migrations, models


#  LOS METROS DE CABLE SE COBRAN POR TRAMOS  --  01/12/2026
#
#  El usuario: «si, agregalo por tramos» (de 30 a 50 m un precio, desde 50 otro).
#  La regla simple de la 0070 (metros incluidos + precio por metro) es un tramo
#  solo: la que ya tenga precio se copia como tal, y nada cambia de cobro.
def _copiar_la_regla_simple(apps, schema_editor):
    PuntosDeTv = apps.get_model("campo", "PuntosDeTv")
    for c in PuntosDeTv.objects.filter(precio_metro_adicional__gt=0):
        def numero(d):
            return int(d) if d == d.to_integral_value() else float(d)
        c.tramos_de_metros = [{"desde": numero(c.metros_incluidos),
                               "precio": numero(c.precio_metro_adicional)}]
        c.save(update_fields=["tramos_de_metros"])


class Migration(migrations.Migration):

    dependencies = [
        ('campo', '0070_cobro_de_los_puntos_de_tv'),
    ]

    operations = [
        migrations.AddField(
            model_name='puntosdetv',
            name='tramos_de_metros',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.RunPython(_copiar_la_regla_simple, migrations.RunPython.noop),
    ]
