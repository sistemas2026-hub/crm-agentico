# Reiniciar los intentos del contrato del proveedor (11/12/2026): cada ronda es
# otra serie de claves idempotentes en el motor. Ver
# SPEC/objetivos/anular-contrato-borrado-en-el-proveedor.md.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('campo', '0077_leccion_de_foto'),
    ]

    operations = [
        migrations.AddField(
            model_name='contratodeservicio',
            name='firma_proveedor_ronda',
            field=models.PositiveSmallIntegerField(default=1),
        ),
    ]
