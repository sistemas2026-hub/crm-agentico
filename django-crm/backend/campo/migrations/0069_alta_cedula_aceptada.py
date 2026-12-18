# LA CEDULA QUE YA ESTA EN EL PROVEEDOR  --  30/11/2026.
#
# El alta se frena si en el proveedor ya hay un cliente con esa cedula, y una
# persona decide. Esta columna guarda que esa persona dijo «es otro servicio de
# la misma persona»: los pedidos siguientes se crean igual. Solo agrega una
# columna con valor por defecto: no toca ninguna fila existente.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('campo', '0068_ancho_de_banda_del_plan'),
    ]

    operations = [
        migrations.AddField(
            model_name='contratodeservicio',
            name='alta_cedula_aceptada',
            field=models.BooleanField(default=False),
        ),
    ]
