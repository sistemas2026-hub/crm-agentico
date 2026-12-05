# EL TECNICO EN LA FICHA DEL PROVEEDOR  --  28/11/2026.
#
# Que usuario del proveedor es cada tecnico de campo, elegido una vez por la
# oficina (vacia: la ficha queda con el tecnico que ponga el proveedor, como
# hasta hoy). Solo agrega una columna con valor por defecto: no toca ninguna
# fila existente.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('campo', '0068_ancho_de_banda_del_plan'),
    ]

    operations = [
        migrations.AddField(
            model_name='configuraciondecontrato',
            name='tecnicos_en_el_proveedor',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
