from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from rentals.models import ListingPromotion, PromotionPlan, RentalListing


User = get_user_model()


DEFAULT_PLANS = [
    ("starter", "Starter", "3 kun top placement", 3, 19999, 1),
    ("pro", "Pro", "5 kun boosted placement", 5, 24999, 2),
    ("premium", "Premium", "7 kun strongest placement", 7, 29999, 3),
]


SAMPLE_LISTINGS = [
    ("Sample Chilonzor Loft 01", "Chilonzor", "Novza", 420, 58, 2, 9, 3),
    ("Sample Family Flat 02", "Mirabad", "Oybek", 680, 84, 3, 12, 7),
    ("Sample Yunusobod View 03", "Yunusabad", "Bodomzor", 760, 92, 3, 16, 11),
    ("Sample Cozy Nest 04", "Yakkasaroy", "Ming Urik", 510, 61, 2, 7, 4),
    ("Sample Park Residence 05", "Shayxontohur", "Gafur Gulom", 845, 103, 4, 14, 9),
    ("Sample Metro Side 06", "Olmazor", "Beruniy", 470, 56, 2, 5, 2),
    ("Sample Premium Corner 07", "Chilonzor", "Chilonzor", 920, 108, 4, 16, 13),
    ("Sample Smart Flat 08", "Mirabad", "Kosmonavtlar", 530, 63, 2, 10, 6),
    ("Sample City Lights 09", "Yunusabad", "Minor", 880, 97, 3, 15, 10),
    ("Sample Garden House 10", "Yakkasaroy", "Abdulla Qodiriy", 605, 72, 3, 9, 5),
    ("Sample Modern Calm 11", "Shayxontohur", "Tinchlik", 495, 54, 2, 8, 4),
    ("Sample Green Avenue 12", "Olmazor", "Chorsu", 560, 66, 2, 11, 8),
    ("Sample Investor Pick 13", "Chilonzor", "Mirzo Ulugbek", 730, 81, 3, 13, 9),
    ("Sample Glass Tower 14", "Mirabad", "Toshkent", 990, 112, 4, 18, 15),
    ("Sample Quiet Court 15", "Yunusabad", "Shahriston", 615, 69, 2, 9, 6),
    ("Sample Riverside 16", "Yakkasaroy", "Paxtakor", 790, 95, 3, 15, 12),
    ("Sample East Wing 17", "Shayxontohur", "Alisher Navoiy", 540, 60, 2, 10, 5),
    ("Sample Compact Plus 18", "Olmazor", "Olmazor", 455, 52, 1, 6, 3),
    ("Sample Skyline Home 19", "Chilonzor", "Bunyodkor", 875, 99, 4, 17, 12),
    ("Sample Work & Live 20", "Mirabad", "Amir Temur", 700, 78, 3, 12, 8),
    ("Sample Student Hub 21", "Yunusabad", "Yunus Rajabiy", 430, 49, 1, 5, 2),
    ("Sample Warm Brick 22", "Yakkasaroy", "Mustaqillik Maydoni", 590, 67, 2, 8, 5),
    ("Sample New Build 23", "Shayxontohur", "Uzbekistan", 940, 110, 4, 20, 17),
    ("Sample Courtyard 24", "Olmazor", "Mashinasozlar", 575, 68, 2, 9, 4),
    ("Sample Simple Luxe 25", "Chilonzor", "Pushkin", 650, 73, 3, 11, 7),
    ("Sample Quiet Top 26", "Mirabad", "Hamid Olimjon", 820, 93, 3, 16, 11),
    ("Sample Sunset Flat 27", "Yunusabad", "Buyuk Ipak Yuli", 615, 70, 2, 10, 7),
    ("Sample Bright Family 28", "Yakkasaroy", "Milliy Bog", 705, 82, 3, 12, 8),
    ("Sample Designer Nest 29", "Shayxontohur", "Beshyogoch", 790, 90, 3, 14, 9),
    ("Sample Golden Key 30", "Olmazor", "Turkiston", 860, 104, 4, 18, 14),
]


class Command(BaseCommand):
    help = "Seed 30 sample accepted listings for local demo/testing."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=30)

    def handle(self, *args, **options):
        count = max(1, min(int(options["count"]), len(SAMPLE_LISTINGS)))
        owners = []
        for index in range(1, 6):
            owner, _ = User.objects.get_or_create(
                email=f"sample.owner{index}@homerent.local",
                defaults={
                    "username": f"sampleowner{index}",
                    "first_name": f"Sample Owner {index}",
                },
            )
            owner.set_password("pass12345")
            owner.save(update_fields=["password"])
            owners.append(owner)

        plans = {}
        for slug, name, description, days, price, rank in DEFAULT_PLANS:
            plan, _ = PromotionPlan.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "description": description,
                    "duration_days": days,
                    "price_uzs": price,
                    "tier_rank": rank,
                    "is_active": True,
                },
            )
            plans[slug] = plan

        created = 0
        for index, (title, district, metro, price, area, rooms, total_floors, floor) in enumerate(SAMPLE_LISTINGS[:count], start=1):
            owner = owners[(index - 1) % len(owners)]
            latitude = 41.24 + (index * 0.0047)
            longitude = 69.18 + (index * 0.0051)
            listing, was_created = RentalListing.objects.get_or_create(
                title=title,
                defaults={
                    "owner": owner,
                    "district": district,
                    "metro": metro,
                    "location": f"{latitude:.6f},{longitude:.6f}",
                    "latitude": round(latitude, 6),
                    "longitude": round(longitude, 6),
                    "price": price,
                    "area": area,
                    "rooms": rooms,
                    "total_floors": total_floors,
                    "floor": floor,
                    "verified_owner": True,
                    "photo_url": f"https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?auto=format&fit=crop&w=900&q=80&sig={index}",
                    "description": f"{district}dagi sample listing {index}. Test, demo va filterlarni tekshirish uchun qo'yildi.",
                    "contact": f"+99890{1000000 + index}",
                    "email": owner.email,
                    "status": RentalListing.STATUS_ACCEPTED,
                },
            )
            if not was_created:
                listing.owner = owner
                listing.district = district
                listing.metro = metro
                listing.location = f"{latitude:.6f},{longitude:.6f}"
                listing.latitude = round(latitude, 6)
                listing.longitude = round(longitude, 6)
                listing.price = price
                listing.area = area
                listing.rooms = rooms
                listing.total_floors = total_floors
                listing.floor = floor
                listing.verified_owner = True
                listing.photo_url = f"https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?auto=format&fit=crop&w=900&q=80&sig={index}"
                listing.description = f"{district}dagi sample listing {index}. Test, demo va filterlarni tekshirish uchun qo'yildi."
                listing.contact = f"+99890{1000000 + index}"
                listing.email = owner.email
                listing.status = RentalListing.STATUS_ACCEPTED
                listing.save()
            created += 1

            if index <= 6 and not listing.promotions.filter(status=ListingPromotion.STATUS_ACTIVE, ends_at__gt=timezone.now()).exists():
                slug = "premium" if index <= 2 else "pro" if index <= 4 else "starter"
                plan = plans[slug]
                now = timezone.now() - timedelta(hours=index)
                ListingPromotion.objects.create(
                    listing=listing,
                    owner=owner,
                    plan=plan,
                    plan_name=plan.name,
                    duration_days=plan.duration_days,
                    price_paid_uzs=plan.price_uzs,
                    tier_rank=plan.tier_rank,
                    started_at=now,
                    ends_at=now + timedelta(days=plan.duration_days),
                )

        self.stdout.write(self.style.SUCCESS(f"{created} ta sample listing tayyor bo'ldi."))
