from __future__ import annotations

import base64
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.contrib.auth import get_user_model
from django.utils import timezone

User = get_user_model()


class RentalListing(models.Model):
    STATUS_PENDING = "pending"
    STATUS_ACCEPTED = "accepted"
    STATUS_DECLINED = "declined"

    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending review"),
        (STATUS_ACCEPTED, "Accepted"),
        (STATUS_DECLINED, "Declined"),
    )

    title = models.CharField(max_length=200)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="rental_listings",
        blank=True,
        null=True,
    )
    district = models.CharField(max_length=100)
    metro = models.CharField(max_length=120, blank=True)
    location = models.CharField(max_length=255, blank=True)
    latitude = models.FloatField(blank=True, null=True)
    longitude = models.FloatField(blank=True, null=True)
    price = models.PositiveIntegerField()
    area = models.PositiveIntegerField()
    rooms = models.PositiveSmallIntegerField()
    total_floors = models.PositiveSmallIntegerField(blank=True, null=True)
    floor = models.PositiveSmallIntegerField(blank=True, null=True)
    view_count = models.PositiveIntegerField(default=0)
    verified_owner = models.BooleanField(default=False)
    photo_data = models.BinaryField(blank=True, null=True)
    photo_content_type = models.CharField(max_length=100, blank=True)
    photo_name = models.CharField(max_length=255, blank=True)
    photo_url = models.URLField(blank=True)
    description = models.TextField(blank=True)
    contact = models.CharField(max_length=160)
    email = models.EmailField(blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    moderation_note = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(blank=True, null=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="reviewed_rental_listings",
        blank=True,
        null=True,
    )
    owner_verification_note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def clean(self):
        if self.total_floors is None and self.floor is None:
            return
        if self.total_floors is None or self.floor is None:
            raise ValidationError(
                {
                    "total_floors": "Set both the building floors and apartment floor.",
                    "floor": "Set both the building floors and apartment floor.",
                }
            )
        if self.total_floors < 1:
            raise ValidationError({"total_floors": "Building floors must be at least 1."})
        if self.floor < 1:
            raise ValidationError({"floor": "Floor must be at least 1."})
        if self.floor > self.total_floors:
            raise ValidationError({"floor": "Floor cannot be above the building height."})

    def __str__(self) -> str:  # pragma: no cover - admin/debug helper
        return f"{self.title} ({self.district})"

    @property
    def main_image(self) -> str:
        placeholder = (
            "https://images.unsplash.com/photo-1505691938895-1758d7feb511"
            "?auto=format&fit=crop&w=900&q=80"
        )
        related_photo = self.photos.first()
        if related_photo:
            return related_photo.display_url
        if self.photo_data and self.photo_content_type:
            encoded = base64.b64encode(self.photo_data).decode()
            return f"data:{self.photo_content_type};base64,{encoded}"
        return self.photo_url or placeholder

    @property
    def floor_label(self) -> str:
        if self.floor and self.total_floors:
            return f"{self.floor}/{self.total_floors}"
        return ""


class ListingPhoto(models.Model):
    listing = models.ForeignKey(
        RentalListing, on_delete=models.CASCADE, related_name="photos"
    )
    image = models.ImageField(upload_to="listing_photos/", blank=True, null=True)
    image_data = models.BinaryField(blank=True, null=True)
    image_content_type = models.CharField(max_length=100, blank=True)
    image_name = models.CharField(max_length=255, blank=True)
    url = models.URLField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    image_hash = models.CharField(max_length=64, blank=True)
    suspicion_score = models.PositiveSmallIntegerField(default=0)
    suspicion_reason = models.TextField(blank=True)
    is_flagged = models.BooleanField(default=False)

    class Meta:
        ordering = ("id",)

    def __str__(self) -> str:  # pragma: no cover - admin helper
        return f"Photo for {self.listing_id}"

    @property
    def display_url(self) -> str:
        if self.image:
            return self.image.url
        if self.image_data and self.image_content_type:
            encoded = base64.b64encode(self.image_data).decode()
            return f"data:{self.image_content_type};base64,{encoded}"
        return self.url


class UserComment(models.Model):
    name = models.CharField(max_length=80, blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover - admin/debug helper
        return f"{self.name or 'Guest'}: {self.message[:30]}"


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    avatar = models.ImageField(upload_to="avatars/", blank=True, null=True)

    def __str__(self) -> str:  # pragma: no cover
        return f"Profile of {self.user}"


class Wish(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishes")
    listing = models.ForeignKey(RentalListing, on_delete=models.CASCADE, related_name="wishes")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "listing")
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.user} -> {self.listing}"


class Conversation(models.Model):
    listing = models.ForeignKey(
        RentalListing, on_delete=models.CASCADE, related_name="conversations"
    )
    renter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="renter_conversations",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="owner_conversations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-last_message_at",)
        unique_together = ("listing", "renter", "owner")

    def __str__(self) -> str:  # pragma: no cover
        return f"Conversation #{self.pk} for listing {self.listing_id}"


class Message(models.Model):
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_messages"
    )
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ("created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Message #{self.pk} in conversation {self.conversation_id}"


class SupportThread(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="support_threads",
    )
    admin = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="assigned_support_threads",
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Support thread #{self.pk} for {self.user}"


class SupportMessage(models.Model):
    thread = models.ForeignKey(
        SupportThread, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="support_messages",
    )
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ("created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Support message #{self.pk} in thread {self.thread_id}"


class ViewingRequest(models.Model):
    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_DECLINED = "declined"

    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_DECLINED, "Declined"),
    )

    listing = models.ForeignKey(
        RentalListing, on_delete=models.CASCADE, related_name="viewing_requests"
    )
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="viewing_requests",
    )
    requested_for = models.DateTimeField()
    note = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    owner_response = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Viewing request #{self.pk} for listing {self.listing_id}"


class OwnerVerificationDocument(models.Model):
    TYPE_PASSPORT = "passport"
    TYPE_PROPERTY = "property"
    TYPE_CONTRACT = "contract"

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"

    TYPE_CHOICES = (
        (TYPE_PASSPORT, "Passport / ID"),
        (TYPE_PROPERTY, "Ownership / cadastral document"),
        (TYPE_CONTRACT, "Supporting contract"),
    )
    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="verification_documents",
    )
    listing = models.ForeignKey(
        RentalListing,
        on_delete=models.CASCADE,
        related_name="verification_documents",
        blank=True,
        null=True,
    )
    document_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    document_file = models.FileField(upload_to="verification_docs/")
    note = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    admin_note = models.CharField(max_length=255, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="reviewed_verification_documents",
        blank=True,
        null=True,
    )
    reviewed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Verification doc #{self.pk} for {self.user}"


class ComplaintReport(models.Model):
    CATEGORY_FAKE = "fake"
    CATEGORY_FRAUD = "fraud"
    CATEGORY_ABUSE = "abuse"
    CATEGORY_INCORRECT = "incorrect"
    CATEGORY_OTHER = "other"

    STATUS_OPEN = "open"
    STATUS_IN_REVIEW = "in_review"
    STATUS_RESOLVED = "resolved"
    STATUS_REJECTED = "rejected"

    CATEGORY_CHOICES = (
        (CATEGORY_FAKE, "Fake photos or listing"),
        (CATEGORY_FRAUD, "Fraud or scam"),
        (CATEGORY_ABUSE, "Abusive behavior"),
        (CATEGORY_INCORRECT, "Incorrect information"),
        (CATEGORY_OTHER, "Other"),
    )
    STATUS_CHOICES = (
        (STATUS_OPEN, "Open"),
        (STATUS_IN_REVIEW, "In review"),
        (STATUS_RESOLVED, "Resolved"),
        (STATUS_REJECTED, "Rejected"),
    )

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="submitted_reports",
    )
    listing = models.ForeignKey(
        RentalListing,
        on_delete=models.CASCADE,
        related_name="complaint_reports",
        blank=True,
        null=True,
    )
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="reports_against_user",
        blank=True,
        null=True,
    )
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    message = models.TextField()
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN
    )
    admin_note = models.CharField(max_length=255, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="reviewed_reports",
        blank=True,
        null=True,
    )
    reviewed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Report #{self.pk} by {self.reporter}"


class ModerationAuditLog(models.Model):
    ACTION_LISTING_ACCEPTED = "listing_accepted"
    ACTION_LISTING_DECLINED = "listing_declined"
    ACTION_LISTING_PENDING = "listing_pending"
    ACTION_OWNER_VERIFIED = "owner_verified"
    ACTION_OWNER_UNVERIFIED = "owner_unverified"
    ACTION_VERIFICATION_APPROVED = "verification_approved"
    ACTION_VERIFICATION_REJECTED = "verification_rejected"
    ACTION_REPORT_UPDATED = "report_updated"

    ACTION_CHOICES = (
        (ACTION_LISTING_ACCEPTED, "Listing accepted"),
        (ACTION_LISTING_DECLINED, "Listing declined"),
        (ACTION_LISTING_PENDING, "Listing pending"),
        (ACTION_OWNER_VERIFIED, "Owner verified"),
        (ACTION_OWNER_UNVERIFIED, "Owner unverified"),
        (ACTION_VERIFICATION_APPROVED, "Verification approved"),
        (ACTION_VERIFICATION_REJECTED, "Verification rejected"),
        (ACTION_REPORT_UPDATED, "Report updated"),
    )

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="moderation_logs",
        blank=True,
        null=True,
    )
    listing = models.ForeignKey(
        RentalListing,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
        blank=True,
        null=True,
    )
    action = models.CharField(max_length=40, choices=ACTION_CHOICES)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.get_action_display()} by {self.actor}"


class PromotionPlan(models.Model):
    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=160, blank=True)
    duration_days = models.PositiveSmallIntegerField(default=3)
    price_uzs = models.PositiveIntegerField(default=0)
    tier_rank = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-tier_rank", "price_uzs", "pk")

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.name} ({self.duration_days}d)"


class ListingPromotion(models.Model):
    STATUS_ACTIVE = "active"
    STATUS_EXPIRED = "expired"
    STATUS_CANCELLED = "cancelled"

    STATUS_CHOICES = (
        (STATUS_ACTIVE, "Active"),
        (STATUS_EXPIRED, "Expired"),
        (STATUS_CANCELLED, "Cancelled"),
    )

    listing = models.ForeignKey(
        RentalListing,
        on_delete=models.CASCADE,
        related_name="promotions",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="listing_promotions",
    )
    plan = models.ForeignKey(
        PromotionPlan,
        on_delete=models.PROTECT,
        related_name="listing_promotions",
    )
    plan_name = models.CharField(max_length=80)
    duration_days = models.PositiveSmallIntegerField(default=3)
    price_paid_uzs = models.PositiveIntegerField(default=0)
    tier_rank = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    started_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-started_at", "-created_at")

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.listing} -> {self.plan_name}"

    @property
    def is_live(self) -> bool:
        return self.status == self.STATUS_ACTIVE and self.ends_at > timezone.now()

    def save(self, *args, **kwargs):
        if not self.plan_name and self.plan_id:
            self.plan_name = self.plan.name
        if not self.duration_days and self.plan_id:
            self.duration_days = self.plan.duration_days
        if not self.price_paid_uzs and self.plan_id:
            self.price_paid_uzs = self.plan.price_uzs
        if not self.tier_rank and self.plan_id:
            self.tier_rank = self.plan.tier_rank
        if not self.ends_at:
            self.ends_at = self.started_at + timedelta(days=self.duration_days or 0)
        super().save(*args, **kwargs)
