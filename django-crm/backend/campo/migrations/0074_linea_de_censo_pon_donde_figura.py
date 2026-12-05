# En cual puerto figura el precinto de «otro PON» (03/12/2026).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('campo', '0073_censo_con_pon'),
    ]

    operations = [
        migrations.AddField(
            model_name='lineadecenso',
            name='pon_donde_figura',
            field=models.JSONField(blank=True, null=True),
        ),
    ]
