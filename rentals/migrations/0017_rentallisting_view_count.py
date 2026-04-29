from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rentals", "0016_rentallisting_floor_rentallisting_total_floors"),
    ]

    operations = [
        migrations.AddField(
            model_name="rentallisting",
            name="view_count",
            field=models.PositiveIntegerField(default=0),
        ),
    ]
