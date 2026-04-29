from __future__ import annotations

from io import BytesIO
from datetime import timedelta
import shutil
import tempfile
from unittest.mock import patch

from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponseRedirect
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from telegram_bot.admin import TelegramAccountAdmin
from telegram_bot.models import (
    TelegramAccount,
    TelegramAuthSession,
    TelegramBroadcast,
    TelegramDeliveryLog,
)
from telegram_bot.services import handle_start_command

from .admin import OwnerVerificationDocumentAdmin, RentalListingAdmin
from .models import (
    ComplaintReport,
    Conversation,
    Message,
    ModerationAuditLog,
    OwnerVerificationDocument,
    ListingPromotion,
    PromotionPlan,
    RentalListing,
    SupportMessage,
    SupportThread,
    UserComment,
    ViewingRequest,
)
from .utils import display_name_for_user
from .views import _humanize_location, _relative_time

User = get_user_model()
TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="homerent-test-media-")


TEST_SETTINGS = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    MEDIA_ROOT=TEST_MEDIA_ROOT,
    TELEGRAM_BOT_TOKEN="test-token",
    TELEGRAM_BOT_USERNAME="homerent_test_bot",
)


@TEST_SETTINGS
class RentalFeatureTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)

    def _gallery_photo(self, name="flat.jpg"):
        buffer = BytesIO()
        Image.new("RGB", (48, 48), color="white").save(buffer, format="JPEG")
        return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/jpeg")

    def _telegram_auth_session(self, purpose, *, session_user=None, linked_user=None, code="246810"):
        index = TelegramAuthSession.objects.count() + TelegramAccount.objects.count() + 1
        telegram_account = TelegramAccount.objects.create(
            user=linked_user,
            telegram_user_id=700000 + index,
            chat_id=800000 + index,
            username=f"tguser{index}",
            first_name=f"Telegram {index}",
            linked_at=timezone.now() if linked_user else None,
        )
        auth_session = TelegramAuthSession.objects.create(
            purpose=purpose,
            user=session_user,
            telegram_account=telegram_account,
            token=f"telegram-session-{purpose}-{index}",
            code_hash=make_password(code),
            code_sent_at=timezone.now(),
            code_expires_at=timezone.now() + timedelta(minutes=5),
            expires_at=timezone.now() + timedelta(minutes=30),
        )
        return auth_session, telegram_account, code

    def _linked_telegram_account(self, user, suffix=""):
        index = TelegramAccount.objects.count() + 1
        return TelegramAccount.objects.create(
            user=user,
            telegram_user_id=900000 + index,
            chat_id=910000 + index,
            username=f"linked{suffix or index}",
            first_name=f"Linked {suffix or index}",
            linked_at=timezone.now(),
        )

    def _promotion_plan(self, slug="starter", *, name="Starter", days=3, price=19999, rank=1):
        return PromotionPlan.objects.create(
            slug=f"{slug}-{PromotionPlan.objects.count() + 1}",
            name=name,
            duration_days=days,
            price_uzs=price,
            tier_rank=rank,
            is_active=True,
        )

    def setUp(self):
        self.client = Client()
        self.factory = RequestFactory()
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            password="pass12345",
        )
        self.renter = User.objects.create_user(
            username="renter",
            email="renter@example.com",
            password="pass12345",
        )
        self.admin_user = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="pass12345",
        )
        self.listing = RentalListing.objects.create(
            title="Chilonzor flat",
            owner=self.owner,
            district="Chilonzor",
            metro="Novza",
            location="41.311081,69.240562",
            price=450,
            area=60,
            rooms=2,
            total_floors=9,
            floor=3,
            description="Nice flat",
            contact="+998901112233",
            email=self.owner.email,
            status=RentalListing.STATUS_ACCEPTED,
        )

    def test_auth_pages_render(self):
        self.assertEqual(self.client.get(reverse("account_login")).status_code, 200)
        self.assertEqual(self.client.get(reverse("account_signup")).status_code, 200)
        self.assertEqual(self.client.get(reverse("account_reset_password")).status_code, 200)

    def test_password_reset_page_is_telegram_only(self):
        response = self.client.get(reverse("account_reset_password"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Reset with Telegram")
        self.assertContains(response, 'id="id_telegram_reset_code"', html=False)
        self.assertNotContains(response, 'id="id_email"', html=False)

    def test_signup_saves_name_and_uses_it_in_ui(self):
        auth_session, telegram_account, code = self._telegram_auth_session(TelegramAuthSession.PURPOSE_SIGNUP)
        response = self.client.post(
            reverse("account_signup"),
            {
                "name": "Ali Valiyev",
                "email": "ali@example.com",
                "password1": "pass12345!",
                "password2": "pass12345!",
                "telegram_token": auth_session.token,
                "telegram_code": code,
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email="ali@example.com")
        self.assertEqual(user.first_name, "Ali Valiyev")
        telegram_account.refresh_from_db()
        self.assertEqual(telegram_account.user, user)
        self.assertContains(response, "Ali Valiyev")

    def test_display_name_prefers_name_then_username_over_email(self):
        named_user = User.objects.create_user(
            username="nameduser",
            email="named@example.com",
            password="pass12345",
            first_name="Sherzod",
        )
        self.assertEqual(display_name_for_user(named_user), "Sherzod")

        unnamed_user = User.objects.create_user(
            username="fallbackuser",
            email="fallback@example.com",
            password="pass12345",
        )
        self.assertEqual(display_name_for_user(unnamed_user), "fallbackuser")

    def test_base_template_contains_global_loader(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="page-loader"', html=False)
        self.assertContains(response, "loader-golden.svg")

    def test_send_message_creates_conversation_and_message(self):
        self.client.force_login(self.renter)
        response = self.client.post(
            reverse("send_message", args=[self.listing.pk]),
            {"message": "Salom, bu uy hali bo'shmi?"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(Message.objects.count(), 1)
        conversation = Conversation.objects.get()
        self.assertEqual(conversation.owner, self.owner)
        self.assertEqual(conversation.renter, self.renter)

    def test_viewing_request_flow(self):
        self.client.force_login(self.renter)
        viewing_time = (timezone.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
        response = self.client.post(
            reverse("request_viewing", args=[self.listing.pk]),
            {"requested_for": viewing_time, "note": "Can I visit in the evening?"},
        )
        self.assertEqual(response.status_code, 302)
        request_obj = ViewingRequest.objects.get()
        self.assertEqual(request_obj.requester, self.renter)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("update_viewing_request", args=[request_obj.pk]),
            {"status": ViewingRequest.STATUS_APPROVED, "owner_response": "Come at 19:00"},
        )
        self.assertEqual(response.status_code, 302)
        request_obj.refresh_from_db()
        self.assertEqual(request_obj.status, ViewingRequest.STATUS_APPROVED)

    def test_report_creation(self):
        self.client.force_login(self.renter)
        response = self.client.post(
            reverse("submit_report", args=[self.listing.pk]),
            {"category": ComplaintReport.CATEGORY_INCORRECT, "message": "Price looks misleading in the description."},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ComplaintReport.objects.count(), 1)
        report = ComplaintReport.objects.get()
        self.assertEqual(report.reporter, self.renter)
        self.assertEqual(report.reported_user, self.owner)

    def test_owner_verification_upload_and_admin_approval(self):
        self.client.force_login(self.owner)
        document = SimpleUploadedFile("passport.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        response = self.client.post(
            reverse("dashboard"),
            {
                "action": "upload_verification_document",
                "document_type": OwnerVerificationDocument.TYPE_PASSPORT,
                "listing_id": str(self.listing.pk),
                "note": "Passport copy",
                "document_file": document,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("verification_uploaded=1", response.url)
        verification = OwnerVerificationDocument.objects.get()
        self.assertEqual(verification.user, self.owner)
        follow_up = self.client.get(response.url)
        self.assertEqual(follow_up.status_code, 200)
        self.assertEqual(OwnerVerificationDocument.objects.count(), 1)
        self.assertContains(follow_up, "verification-success-toast")
        self.assertContains(follow_up, "Your details were received.")

        ma = OwnerVerificationDocumentAdmin(OwnerVerificationDocument, site)
        ma.message_user = lambda *args, **kwargs: None
        request = self.factory.post("/")
        request.user = self.admin_user
        ma.mark_approved(request, OwnerVerificationDocument.objects.filter(pk=verification.pk))
        verification.refresh_from_db()
        self.listing.refresh_from_db()
        self.assertEqual(verification.status, OwnerVerificationDocument.STATUS_APPROVED)
        self.assertTrue(self.listing.verified_owner)
        self.assertTrue(
            ModerationAuditLog.objects.filter(action=ModerationAuditLog.ACTION_VERIFICATION_APPROVED).exists()
        )

    def test_admin_moderation_creates_audit_log(self):
        pending_listing = RentalListing.objects.create(
            title="Pending flat",
            owner=self.owner,
            district="Mirabad",
            metro="Oybek",
            location="41.30,69.28",
            price=700,
            area=70,
            rooms=3,
            contact="+998901234567",
            email=self.owner.email,
            status=RentalListing.STATUS_PENDING,
        )
        admin_instance = RentalListingAdmin(RentalListing, site)
        admin_instance.message_user = lambda *args, **kwargs: None
        request = self.factory.post("/")
        request.user = self.admin_user
        admin_instance.mark_accepted(request, RentalListing.objects.filter(pk=pending_listing.pk))
        pending_listing.refresh_from_db()
        self.assertEqual(pending_listing.status, RentalListing.STATUS_ACCEPTED)
        self.assertTrue(
            ModerationAuditLog.objects.filter(
                listing=pending_listing,
                action=ModerationAuditLog.ACTION_LISTING_ACCEPTED,
                actor=self.admin_user,
            ).exists()
        )

    def test_admin_can_send_custom_message_to_selected_telegram_accounts(self):
        account = self._linked_telegram_account(self.renter, "msg")
        admin_instance = TelegramAccountAdmin(TelegramAccount, site)
        admin_instance.message_user = lambda *args, **kwargs: None
        request = self.factory.post("/", {"apply": "1", "message": "Test admin xabari"})
        request.user = self.admin_user

        with patch("telegram_bot.services.send_message", return_value={"message_id": 501}) as mocked_send:
            response = admin_instance.send_admin_message(request, TelegramAccount.objects.filter(pk=account.pk))

        self.assertIsInstance(response, HttpResponseRedirect)
        broadcast = TelegramBroadcast.objects.get(kind=TelegramBroadcast.KIND_MESSAGE)
        self.assertEqual(broadcast.audience_count, 1)
        self.assertEqual(broadcast.sent_count, 1)
        self.assertEqual(broadcast.failed_count, 0)
        self.assertEqual(TelegramDeliveryLog.objects.filter(broadcast=broadcast, status="sent").count(), 1)
        mocked_send.assert_called_once()

    def test_admin_can_send_random_verified_listing_to_selected_telegram_accounts(self):
        account = self._linked_telegram_account(self.renter, "promo")
        self.listing.verified_owner = True
        self.listing.save(update_fields=["verified_owner"])

        admin_instance = TelegramAccountAdmin(TelegramAccount, site)
        admin_instance.message_user = lambda *args, **kwargs: None
        request = self.factory.post("/")
        request.user = self.admin_user

        with patch("telegram_bot.services.send_message", return_value={"message_id": 777}) as mocked_send:
            admin_instance.send_random_verified_listing(request, TelegramAccount.objects.filter(pk=account.pk))

        broadcast = TelegramBroadcast.objects.get(kind=TelegramBroadcast.KIND_LISTING)
        self.assertTrue(broadcast.is_random_listing)
        self.assertEqual(broadcast.listing, self.listing)
        self.assertEqual(broadcast.sent_count, 1)
        self.assertEqual(TelegramDeliveryLog.objects.filter(broadcast=broadcast, status="sent").count(), 1)
        mocked_send.assert_called_once()

    def test_admin_can_send_selected_verified_listing_to_all_linked_telegram_users(self):
        self._linked_telegram_account(self.owner, "owner")
        self._linked_telegram_account(self.renter, "renter")
        self.listing.verified_owner = True
        self.listing.save(update_fields=["verified_owner"])

        admin_instance = RentalListingAdmin(RentalListing, site)
        admin_instance.message_user = lambda *args, **kwargs: None
        request = self.factory.post("/")
        request.user = self.admin_user

        with patch("telegram_bot.services.send_message", return_value={"message_id": 913}) as mocked_send:
            admin_instance.send_verified_listing_promo(request, RentalListing.objects.filter(pk=self.listing.pk))

        broadcast = TelegramBroadcast.objects.get(kind=TelegramBroadcast.KIND_LISTING, is_random_listing=False)
        self.assertEqual(broadcast.listing, self.listing)
        self.assertEqual(broadcast.audience_count, 2)
        self.assertEqual(broadcast.sent_count, 2)
        self.assertEqual(TelegramDeliveryLog.objects.filter(broadcast=broadcast, status="sent").count(), 2)
        self.assertEqual(mocked_send.call_count, 2)

    def test_rent_page_pagination(self):
        for index in range(12):
            RentalListing.objects.create(
                title=f"Flat {index}",
                owner=self.owner,
                district="Chilonzor",
                metro="Novza",
                location=f"41.31{index},69.24{index}",
                price=300 + index,
                area=55,
                rooms=2,
                contact="+998901112233",
                email=self.owner.email,
                status=RentalListing.STATUS_ACCEPTED,
            )
        response = self.client.get(reverse("rent"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["listings"]), 9)
        self.assertEqual(response.context["page_obj"].number, 1)

        response = self.client.get(reverse("rent"), {"page": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 2)

    def test_rent_page_can_filter_by_floor(self):
        second_listing = RentalListing.objects.create(
            title="Upper floor flat",
            owner=self.owner,
            district="Chilonzor",
            metro="Novza",
            location="41.321081,69.250562",
            price=520,
            area=58,
            rooms=2,
            total_floors=12,
            floor=7,
            contact="+998901112233",
            email=self.owner.email,
            status=RentalListing.STATUS_ACCEPTED,
        )

        response = self.client.get(reverse("rent"), {"floor": "3"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.listing.title)
        self.assertNotContains(response, second_listing.title)
        self.assertEqual(response.context["filters"]["floor"], "3")

    def test_dashboard_can_activate_promotion_for_verified_listing(self):
        plan = self._promotion_plan(days=5, price=24999, rank=2)
        self.listing.verified_owner = True
        self.listing.save(update_fields=["verified_owner"])

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("dashboard"),
            {
                "action": "activate_promotion",
                "listing_id": str(self.listing.pk),
                "plan_id": str(plan.pk),
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        promotion = ListingPromotion.objects.get(listing=self.listing)
        self.assertEqual(promotion.plan, plan)
        self.assertEqual(promotion.status, ListingPromotion.STATUS_ACTIVE)
        self.assertContains(response, "Promo faollashtirildi")

    def test_rent_page_prioritizes_promoted_listings(self):
        premium_plan = self._promotion_plan(slug="premium", name="Premium", days=7, price=29999, rank=3)
        basic_plan = self._promotion_plan(slug="starter", name="Starter", days=3, price=19999, rank=1)
        second_listing = RentalListing.objects.create(
            title="Premium promoted flat",
            owner=self.owner,
            district="Mirabad",
            metro="Oybek",
            location="41.321081,69.250562",
            price=520,
            area=58,
            rooms=2,
            total_floors=12,
            floor=7,
            contact="+998901112233",
            email=self.owner.email,
            status=RentalListing.STATUS_ACCEPTED,
            verified_owner=True,
        )
        self.listing.verified_owner = True
        self.listing.save(update_fields=["verified_owner"])

        now = timezone.now()
        ListingPromotion.objects.create(
            listing=self.listing,
            owner=self.owner,
            plan=basic_plan,
            plan_name=basic_plan.name,
            duration_days=basic_plan.duration_days,
            price_paid_uzs=basic_plan.price_uzs,
            tier_rank=basic_plan.tier_rank,
            started_at=now - timedelta(hours=1),
            ends_at=now + timedelta(days=basic_plan.duration_days),
        )
        ListingPromotion.objects.create(
            listing=second_listing,
            owner=self.owner,
            plan=premium_plan,
            plan_name=premium_plan.name,
            duration_days=premium_plan.duration_days,
            price_paid_uzs=premium_plan.price_uzs,
            tier_rank=premium_plan.tier_rank,
            started_at=now,
            ends_at=now + timedelta(days=premium_plan.duration_days),
        )

        response = self.client.get(reverse("rent"))
        self.assertEqual(response.status_code, 200)
        ordered = list(response.context["listings"])
        self.assertEqual(ordered[0].pk, second_listing.pk)
        self.assertEqual(ordered[1].pk, self.listing.pk)
        self.assertContains(response, "Promoted")

    def test_seed_sample_listings_command_creates_thirty_records(self):
        call_command("seed_sample_listings", count=30)
        seeded = RentalListing.objects.filter(title__startswith="Sample ").count()
        self.assertEqual(seeded, 30)
        self.assertGreaterEqual(PromotionPlan.objects.count(), 3)

    def test_comments_are_paginated(self):
        for index in range(6):
            UserComment.objects.create(name=f"User {index}", message=f"Comment message {index}")
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["comments"]), 4)
        self.assertEqual(response.context["comments_page"].number, 1)

        response = self.client.get(reverse("home"), {"comment_page": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["comments_page"].number, 2)

    def test_post_listing_accepts_gallery_photo_without_exif(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            f"{reverse('post')}?lang=uz",
            {
                "title": "Gallery flat",
                "district": "Chilonzor",
                "metro": "Novza",
                "location": "41.311081,69.240562",
                "price": "550",
                "rooms": "2",
                "area": "65",
                "total_floors": "12",
                "floor": "5",
                "description": "Original gallery photo upload test.",
                "contact": "+998901112233",
                "email": self.owner.email,
                "latitude": "41.311081",
                "longitude": "69.240562",
                "photo_files": self._gallery_photo(),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("submitted=1", response.url)
        created = RentalListing.objects.get(title="Gallery flat")
        self.assertEqual(created.status, RentalListing.STATUS_PENDING)
        self.assertEqual(created.owner, self.owner)
        self.assertAlmostEqual(created.latitude, 41.311081)
        self.assertAlmostEqual(created.longitude, 69.240562)
        self.assertEqual(created.total_floors, 12)
        self.assertEqual(created.floor, 5)
        self.assertEqual(created.photos.count(), 1)
        self.assertFalse(created.photo_data)
        self.assertTrue(created.photos.first().image.name.startswith("listing_photos/"))
        follow_up = self.client.get(response.url)
        self.assertEqual(follow_up.status_code, 200)
        self.assertContains(follow_up, "qabul yoki rad etiladi")
        self.assertContains(follow_up, "post-success-toast")

    def test_post_listing_rejects_coordinates_outside_tashkent(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            f"{reverse('post')}?lang=uz",
            {
                "title": "Far away flat",
                "district": "Outside",
                "metro": "None",
                "location": "40.000000,70.000000",
                "price": "400",
                "rooms": "2",
                "area": "55",
                "total_floors": "9",
                "floor": "3",
                "description": "Outside Tashkent test.",
                "contact": "+998901112233",
                "email": self.owner.email,
                "latitude": "40.000000",
                "longitude": "70.000000",
                "photo_files": self._gallery_photo("outside.jpg"),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Toshkentdan tashqarida")
        self.assertFalse(RentalListing.objects.filter(title="Far away flat").exists())

    def test_comment_submission_uses_redirect_after_post(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("home"),
            {"comment_form": "1", "name": "Ali", "message": "Juda qulay platforma ekan."},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("commented=1", response.url)
        self.assertEqual(UserComment.objects.count(), 1)

        follow_up = self.client.get(response.url)
        self.assertEqual(follow_up.status_code, 200)
        self.assertEqual(UserComment.objects.count(), 1)

    def test_anonymous_user_sees_comment_auth_gate(self):
        response = self.client.get(reverse("home"), {"lang": "uz"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fikr qoldirish uchun avval kiring")
        self.assertContains(response, reverse("account_login"))
        self.assertNotContains(response, 'name="comment_form"', html=False)

    def test_anonymous_comment_post_shows_auth_error(self):
        response = self.client.post(reverse("home"), {"comment_form": "1", "message": "Salom dunyo"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please log in or sign up before leaving a comment.")
        self.assertEqual(UserComment.objects.count(), 0)

    def test_relative_time_render_and_home_render(self):
        comment = UserComment.objects.create(name="Ali", message="Zo'r loyiha.")
        comment.created_at = timezone.now() - timedelta(hours=2)
        comment.save(update_fields=["created_at"])

        self.assertEqual(_relative_time(comment.created_at, "uz"), "2 soat oldin")

        response = self.client.get(reverse("home"), {"lang": "uz"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "2 soat oldin")

    def test_map_page_renders(self):
        response = self.client.get(reverse("rent_map"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "rent-map-data")
        self.assertContains(response, "rent-map-locate")
        self.assertContains(response, self.listing.title)

    def test_listing_detail_shows_floor_info(self):
        response = self.client.get(reverse("listing_detail", args=[self.listing.pk]), {"lang": "uz"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Etaj")
        self.assertContains(response, "3-etaj / 9 qavatli uy")

    def test_listing_detail_increments_view_count_once_per_session(self):
        detail_url = reverse("listing_detail", args=[self.listing.pk])

        first_response = self.client.get(detail_url)
        self.assertEqual(first_response.status_code, 200)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.view_count, 1)

        second_response = self.client.get(detail_url)
        self.assertEqual(second_response.status_code, 200)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.view_count, 1)

    def test_google_maps_link_is_humanized_for_display(self):
        label = _humanize_location(
            "https://www.google.com/maps/search/chilonzor+metro/@41.2742083,69.2035866,2927m/data=!3m2!1e3!4b1"
        )
        self.assertEqual(label, "Chilonzor Metro")

    def test_dashboard_shows_admin_chat_button(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("dashboard"), {"lang": "uz"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("admin_chat"))
        self.assertContains(response, reverse("account_settings"))
        self.assertNotContains(response, "Ijarachilar va egalar bilan xabarlar")
        self.assertNotContains(response, "live-chat.js")
        self.assertNotContains(response, "Siz yuborgan va e'lonlaringizga tegishli shikoyatlarni kuzating.")
        self.assertNotContains(response, "Password and access")
        self.assertNotContains(response, "Telegram account")

    def test_dashboard_shows_listing_view_metrics_without_viewing_timeline(self):
        self.listing.view_count = 17
        self.listing.save(update_fields=["view_count"])
        ViewingRequest.objects.create(
            listing=self.listing,
            requester=self.renter,
            requested_for=timezone.now() + timedelta(days=2),
            note="Morning works best.",
        )

        self.client.force_login(self.owner)
        response = self.client.get(reverse("dashboard"), {"lang": "uz"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.listing.title)
        self.assertContains(response, "17")
        self.assertNotContains(response, "Kutilayotgan javoblar")
        self.assertNotContains(response, "So'nggi ko'rish faolligi")

    def test_account_settings_can_update_full_name(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("account_settings"),
            {"action": "update_profile_name", "full_name": "Dark Tommy"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.first_name, "Dark Tommy")
        self.assertContains(response, "Dark Tommy")
        self.assertContains(response, "Full name updated.")

    def test_telegram_login_with_code_logs_user_in(self):
        auth_session, telegram_account, code = self._telegram_auth_session(
            TelegramAuthSession.PURPOSE_LOGIN,
            linked_user=self.owner,
        )
        response = self.client.post(
            reverse("telegram_bot:login"),
            {
                "lang": "uz",
                "telegram_token": auth_session.token,
                "telegram_code": code,
                "next": reverse("dashboard"),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("dashboard"))
        self.assertEqual(self.client.session.get("_auth_user_id"), str(self.owner.pk))
        auth_session.refresh_from_db()
        telegram_account.refresh_from_db()
        self.assertIsNotNone(auth_session.consumed_at)
        self.assertEqual(telegram_account.user, self.owner)

    def test_telegram_password_reset_updates_password_and_logs_user_in(self):
        auth_session, telegram_account, code = self._telegram_auth_session(
            TelegramAuthSession.PURPOSE_RESET,
            linked_user=self.owner,
        )
        response = self.client.post(
            reverse("telegram_bot:password_reset"),
            {
                "lang": "uz",
                "telegram_token": auth_session.token,
                "telegram_code": code,
                "password1": "NewPass123!",
                "password2": "NewPass123!",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.owner.refresh_from_db()
        auth_session.refresh_from_db()
        self.assertTrue(self.owner.check_password("NewPass123!"))
        self.assertEqual(self.client.session.get("_auth_user_id"), str(self.owner.pk))
        self.assertIsNotNone(auth_session.consumed_at)
        self.assertContains(response, "Parol yangilandi.")

    def test_dashboard_can_link_telegram_account(self):
        self.client.force_login(self.owner)
        auth_session, telegram_account, code = self._telegram_auth_session(
            TelegramAuthSession.PURPOSE_LINK,
            session_user=self.owner,
        )
        response = self.client.post(
            reverse("telegram_bot:dashboard_link"),
            {
                "lang": "uz",
                "telegram_token": auth_session.token,
                "telegram_code": code,
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        telegram_account.refresh_from_db()
        auth_session.refresh_from_db()
        self.assertEqual(telegram_account.user, self.owner)
        self.assertIsNotNone(auth_session.consumed_at)
        self.assertContains(response, telegram_account.display_name)

    def test_handle_start_command_returns_copy_ready_code_reply(self):
        auth_session, telegram_account, code = self._telegram_auth_session(
            TelegramAuthSession.PURPOSE_LOGIN,
            linked_user=self.owner,
        )
        reply = handle_start_command(
            chat_id=telegram_account.chat_id,
            from_user={
                "id": telegram_account.telegram_user_id,
                "username": telegram_account.username,
                "first_name": telegram_account.first_name,
            },
            token=auth_session.token,
        )
        fresh_code = reply.reply_markup["inline_keyboard"][0][0]["copy_text"]["text"]
        auth_session.refresh_from_db()
        self.assertEqual(reply.parse_mode, "HTML")
        self.assertIn(f"<code>{fresh_code}</code>", reply.text)
        self.assertEqual(len(fresh_code), 6)
        self.assertTrue(auth_session.has_live_code)

    def test_telegram_login_can_recover_recent_signup_link(self):
        signup_session, telegram_account, signup_code = self._telegram_auth_session(
            TelegramAuthSession.PURPOSE_SIGNUP,
        )
        anchor = timezone.now() - timedelta(days=1)
        recovered_user = User.objects.create_user(
            username="recovered",
            email="recovered@example.com",
            password="pass12345",
            first_name="Recovered User",
        )
        recovered_user.date_joined = anchor
        recovered_user.save(update_fields=["date_joined"])
        telegram_account.linked_at = anchor
        telegram_account.save(update_fields=["linked_at", "updated_at"])
        signup_session.verified_at = anchor
        signup_session.consumed_at = anchor
        signup_session.save(update_fields=["verified_at", "consumed_at", "updated_at"])

        login_session, _, login_code = self._telegram_auth_session(
            TelegramAuthSession.PURPOSE_LOGIN,
        )
        login_session.telegram_account = telegram_account
        login_session.code_hash = make_password(login_code)
        login_session.code_sent_at = timezone.now()
        login_session.code_expires_at = timezone.now() + timedelta(minutes=5)
        login_session.save(
            update_fields=["telegram_account", "code_hash", "code_sent_at", "code_expires_at", "updated_at"]
        )

        response = self.client.post(
            reverse("telegram_bot:login"),
            {
                "lang": "uz",
                "telegram_token": login_session.token,
                "telegram_code": login_code,
                "next": reverse("dashboard"),
            },
        )
        self.assertEqual(response.status_code, 302)
        telegram_account.refresh_from_db()
        signup_session.refresh_from_db()
        self.assertEqual(telegram_account.user, recovered_user)
        self.assertEqual(signup_session.user, recovered_user)

    def test_admin_chat_creates_thread_for_user(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("admin_chat"), {"lang": "uz"})
        self.assertEqual(response.status_code, 200)
        thread = SupportThread.objects.get(user=self.owner)
        self.assertEqual(thread.admin, self.admin_user)
        self.assertContains(response, "Admin support chat")

    def test_admin_chat_message_flow(self):
        thread = SupportThread.objects.create(user=self.owner, admin=self.admin_user)
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("reply_admin_chat", args=[thread.pk]),
            {"message": "Admin, e'lonimni tekshirib bering."},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            SupportMessage.objects.filter(thread=thread, sender=self.owner, body__icontains="tekshirib").exists()
        )

        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("admin_chat"), {"thread": thread.pk})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "tekshirib bering")

    def test_dashboard_support_form_lets_user_start_first_message(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("dashboard"),
            {"action": "start_support_message", "message": "Support, savolim bor."},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin_chat"), response.url)
        thread = SupportThread.objects.get(user=self.owner)
        self.assertEqual(thread.admin, self.admin_user)
        self.assertTrue(SupportMessage.objects.filter(thread=thread, sender=self.owner).exists())

    def test_admin_can_reply_from_admin_thread_page(self):
        thread = SupportThread.objects.create(user=self.owner, admin=self.admin_user)
        self.client.force_login(self.admin_user)
        response = self.client.post(
            reverse("admin:rentals_supportthread_reply", args=[thread.pk]),
            {"reply_message": "Savolingiz ko'rib chiqildi."},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            SupportMessage.objects.filter(thread=thread, sender=self.admin_user, body__icontains="ko'rib").exists()
        )

    def test_user_support_chat_shows_admin_reply(self):
        thread = SupportThread.objects.create(user=self.owner, admin=self.admin_user)
        SupportMessage.objects.create(thread=thread, sender=self.admin_user, body="Admin javobi tayyor.")
        self.client.force_login(self.owner)
        response = self.client.get(reverse("admin_chat"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Admin javobi tayyor.")
        self.assertContains(response, "Admin")

    def test_admin_dashboard_shows_signup_chart(self):
        self.listing.view_count = 12
        self.listing.save(update_fields=["view_count"])
        ViewingRequest.objects.create(
            listing=self.listing,
            requester=self.renter,
            requested_for=timezone.now() + timedelta(days=1),
        )
        self.client.force_login(self.admin_user)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Users joined by day")
        self.assertContains(response, "admin-signup-chart")
        self.assertContains(response, "Recent actions")
        self.assertContains(response, "Admin intelligence center")
        self.assertContains(response, "Top viewed listings")
        self.assertContains(response, self.listing.title)
        self.assertContains(response, "Viewing queue")

    def test_run_platform_command_starts_web_and_bot_processes(self):
        started_commands = []

        class FakeProcess:
            def __init__(self, command):
                self.command = command
                self.returncode = None
                self.poll_count = 0

            def poll(self):
                self.poll_count += 1
                if self.poll_count >= 2:
                    self.returncode = 0
                    return 0
                return None

            def terminate(self):
                self.returncode = 0

            def kill(self):
                self.returncode = -9

        def fake_popen(command, cwd=None, creationflags=0):
            started_commands.append(command)
            return FakeProcess(command)

        with patch("rentals.management.commands.run_platform.subprocess.Popen", side_effect=fake_popen), patch(
            "rentals.management.commands.run_platform.time.sleep", return_value=None
        ):
            call_command("run_platform")

        self.assertEqual(len(started_commands), 2)
        self.assertEqual(started_commands[0][2], "runserver")
        self.assertEqual(started_commands[1][2], "run_telegram_bot")
