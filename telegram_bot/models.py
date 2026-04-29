from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class TelegramAccount(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="telegram_account",
        blank=True,
        null=True,
    )
    telegram_user_id = models.BigIntegerField(unique=True)
    chat_id = models.BigIntegerField(unique=True)
    username = models.CharField(max_length=150, blank=True)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    language_code = models.CharField(max_length=32, blank=True)
    linked_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at",)

    def __str__(self) -> str:  # pragma: no cover
        label = self.username or self.first_name or str(self.telegram_user_id)
        return f"Telegram {label}"

    @property
    def display_name(self) -> str:
        if self.username:
            return f"@{self.username}"
        full_name = " ".join(part for part in [self.first_name, self.last_name] if part).strip()
        if full_name:
            return full_name
        return str(self.telegram_user_id)


class TelegramAuthSession(models.Model):
    PURPOSE_SIGNUP = "signup"
    PURPOSE_LOGIN = "login"
    PURPOSE_LINK = "link"
    PURPOSE_RESET = "reset"
    PURPOSE_CHOICES = (
        (PURPOSE_SIGNUP, "Sign up"),
        (PURPOSE_LOGIN, "Log in"),
        (PURPOSE_LINK, "Link account"),
        (PURPOSE_RESET, "Reset password"),
    )

    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="telegram_auth_sessions",
        blank=True,
        null=True,
    )
    telegram_account = models.ForeignKey(
        TelegramAccount,
        on_delete=models.SET_NULL,
        related_name="auth_sessions",
        blank=True,
        null=True,
    )
    token = models.CharField(max_length=96, unique=True, db_index=True)
    code_hash = models.CharField(max_length=128, blank=True)
    code_sent_at = models.DateTimeField(blank=True, null=True)
    code_expires_at = models.DateTimeField(blank=True, null=True)
    verified_at = models.DateTimeField(blank=True, null=True)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Telegram auth {self.purpose} #{self.pk}"

    @property
    def is_active(self) -> bool:
        now = timezone.now()
        return self.consumed_at is None and self.expires_at > now

    @property
    def has_live_code(self) -> bool:
        now = timezone.now()
        return bool(self.code_hash and self.code_expires_at and self.code_expires_at > now)


class TelegramBroadcast(models.Model):
    KIND_MESSAGE = "message"
    KIND_LISTING = "listing"
    KIND_CHOICES = (
        (KIND_MESSAGE, "Admin message"),
        (KIND_LISTING, "Listing promo"),
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="telegram_broadcasts",
        blank=True,
        null=True,
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    listing = models.ForeignKey(
        "rentals.RentalListing",
        on_delete=models.SET_NULL,
        related_name="telegram_broadcasts",
        blank=True,
        null=True,
    )
    message = models.TextField(blank=True)
    is_random_listing = models.BooleanField(default=False)
    audience_count = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        if self.kind == self.KIND_LISTING and self.listing_id:
            return f"Listing promo #{self.pk} for {self.listing}"
        return f"Telegram broadcast #{self.pk}"


class TelegramDeliveryLog(models.Model):
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = (
        (STATUS_SENT, "Sent"),
        (STATUS_FAILED, "Failed"),
    )

    broadcast = models.ForeignKey(
        TelegramBroadcast,
        on_delete=models.CASCADE,
        related_name="deliveries",
    )
    account = models.ForeignKey(
        TelegramAccount,
        on_delete=models.CASCADE,
        related_name="delivery_logs",
    )
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    telegram_message_id = models.BigIntegerField(blank=True, null=True)
    error_message = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Delivery #{self.pk} ({self.status})"
