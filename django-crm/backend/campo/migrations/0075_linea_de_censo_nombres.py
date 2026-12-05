# El nombre de cada cliente del precinto, para la oficina (03/12/2026).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('campo', '0074_linea_de_censo_pon_donde_figura'),
    ]

    operations = [
        migrations.AddField(
            model_name='lineadecenso',
            name='nombres',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
