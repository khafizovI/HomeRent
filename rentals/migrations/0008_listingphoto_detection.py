from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rentals", "0007_profile"),
    ]

    operations = [
        migrations.AddField(
            model_name="listingphoto",
            name="image_hash",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="listingphoto",
            name="is_flagged",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="listingphoto",
            name="suspicion_reason",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="listingphoto",
            name="suspicion_score",
            field=models.PositiveSmallIntegerField(default=0),
        ),
    ]
