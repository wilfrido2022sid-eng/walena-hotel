from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('marketweb', '0012_usuario_huesped'),
    ]

    operations = [
        migrations.AddField(
            model_name='habitacion',
            name='posicion',
            field=models.PositiveSmallIntegerField(default=0, help_text='Orden de la habitación dentro del piso.'),
        ),
    ]
