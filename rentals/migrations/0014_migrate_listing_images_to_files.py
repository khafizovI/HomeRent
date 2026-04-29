import mimetypes
import os

from django.core.files.base import ContentFile
from django.db import migrations


def _image_extension(name: str, content_type: str) -> str:
    ext = os.path.splitext(name or "")[1].lower()
    if ext:
        return ext
    guessed = mimetypes.guess_extension(content_type or "") or ".jpg"
    if guessed == ".jpe":
        return ".jpg"
    return guessed


def _bytes_value(value):
    if value is None:
        return b""
    if isinstance(value, memoryview):
        return value.tobytes()
    return bytes(value)


def move_images_to_media(apps, schema_editor):
    ListingPhoto = apps.get_model("rentals", "ListingPhoto")
    RentalListing = apps.get_model("rentals", "RentalListing")

    for photo in ListingPhoto.objects.exclude(image_data__isnull=True):
        blob = _bytes_value(photo.image_data)
        if not blob:
            continue
        filename = photo.image_name or f"listing-{photo.listing_id}-photo-{photo.pk}{_image_extension(photo.image_name, photo.image_content_type)}"
        photo.image.save(filename, ContentFile(blob), save=False)
        photo.image_data = None
        photo.image_content_type = ""
        photo.image_name = photo.image_name or filename
        photo.save(update_fields=["image", "image_data", "image_content_type", "image_name"])

    for listing in RentalListing.objects.exclude(photo_data__isnull=True):
        blob = _bytes_value(listing.photo_data)
        if not blob:
            continue
        has_photo = ListingPhoto.objects.filter(listing_id=listing.pk).exists()
        if not has_photo:
            filename = listing.photo_name or f"listing-{listing.pk}-main{_image_extension(listing.photo_name, listing.photo_content_type)}"
            photo = ListingPhoto(
                listing_id=listing.pk,
                image_name=filename,
            )
            photo.image.save(filename, ContentFile(blob), save=False)
            photo.save()
        listing.photo_data = None
        listing.photo_content_type = ""
        listing.photo_name = ""
        listing.save(update_fields=["photo_data", "photo_content_type", "photo_name"])


class Migration(migrations.Migration):

    dependencies = [
        ("rentals", "0013_listingphoto_image"),
    ]

    operations = [
        migrations.RunPython(move_images_to_media, migrations.RunPython.noop),
    ]
