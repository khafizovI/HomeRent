from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import timedelta
from html import escape
from pathlib import Path
from random import randrange
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model, login as auth_login
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from rentals.models import RentalListing

from .client import TelegramClientError, send_message, send_photo
from .models import TelegramAccount, TelegramAuthSession, TelegramBroadcast, TelegramDeliveryLog


FLASH_SESSION_KEY = "telegram_auth_flash"
FLOW_SESSION_KEYS = {
    TelegramAuthSession.PURPOSE_SIGNUP: "telegram_signup_session_id",
    TelegramAuthSession.PURPOSE_LOGIN: "telegram_login_session_id",
    TelegramAuthSession.PURPOSE_LINK: "telegram_link_session_id",
    TelegramAuthSession.PURPOSE_RESET: "telegram_reset_session_id",
}


@dataclass(frozen=True)
class TelegramBotReply:
    text: str
    parse_mode: str | None = None
    reply_markup: dict[str, object] | None = None


@dataclass(frozen=True)
class TelegramBroadcastSummary:
    recipient_count: int
    sent_count: int
    failed_count: int
    broadcast_id: int | None = None


def bot_username() -> str:
    return (getattr(settings, "TELEGRAM_BOT_USERNAME", "") or "").strip().lstrip("@")


def bot_is_configured() -> bool:
    return bool(bot_username() and (getattr(settings, "TELEGRAM_BOT_TOKEN", "") or "").strip())


def code_ttl() -> timedelta:
    return timedelta(seconds=int(getattr(settings, "TELEGRAM_AUTH_CODE_TTL", 300)))


def session_ttl() -> timedelta:
    return timedelta(seconds=int(getattr(settings, "TELEGRAM_AUTH_SESSION_TTL", 1800)))


def deep_link_for_token(token: str) -> str:
    username = bot_username()
    if not username:
        return ""
    return f"https://t.me/{username}?start={token}"


def set_flash(request, scope: str, level: str, message: str) -> None:
    request.session[FLASH_SESSION_KEY] = {
        "scope": scope,
        "level": level,
        "message": message,
    }


def pop_flash(request):
    return request.session.pop(FLASH_SESSION_KEY, None)


def _session_storage_key(purpose: str) -> str:
    return FLOW_SESSION_KEYS[purpose]


def _new_session_token() -> str:
    return secrets.token_urlsafe(24)


def _new_login_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _clear_flow_session(request, purpose: str) -> None:
    key = _session_storage_key(purpose)
    if key in request.session:
        del request.session[key]


def ensure_auth_session(request, purpose: str, user=None) -> TelegramAuthSession:
    now = timezone.now()
    storage_key = _session_storage_key(purpose)
    session_id = request.session.get(storage_key)
    auth_session = None
    if session_id:
        auth_session = (
            TelegramAuthSession.objects.select_related("telegram_account", "user")
            .filter(pk=session_id, purpose=purpose)
            .first()
        )
        if auth_session and (not auth_session.is_active or (purpose == TelegramAuthSession.PURPOSE_LINK and auth_session.user_id != getattr(user, "id", None))):
            auth_session = None
    if auth_session is None:
        auth_session = TelegramAuthSession.objects.create(
            purpose=purpose,
            user=user if getattr(user, "is_authenticated", False) else None,
            token=_new_session_token(),
            expires_at=now + session_ttl(),
        )
        request.session[storage_key] = auth_session.pk
    return auth_session


def auth_session_payload(auth_session: TelegramAuthSession) -> dict[str, object]:
    account = auth_session.telegram_account
    return {
        "token": auth_session.token,
        "bot_url": deep_link_for_token(auth_session.token),
        "bot_username": bot_username(),
        "configured": bot_is_configured(),
        "is_ready": bool(account and auth_session.code_sent_at),
        "is_verified": bool(auth_session.verified_at),
        "account_label": account.display_name if account else "",
    }


def build_auth_context(request) -> dict[str, object]:
    match = getattr(request, "resolver_match", None)
    if not match:
        return {"telegram_flash": pop_flash(request)}

    context = {"telegram_flash": pop_flash(request)}
    if match.url_name == "account_signup":
        context["telegram_signup"] = auth_session_payload(
            ensure_auth_session(request, TelegramAuthSession.PURPOSE_SIGNUP)
        )
    elif match.url_name == "account_login":
        context["telegram_login"] = auth_session_payload(
            ensure_auth_session(request, TelegramAuthSession.PURPOSE_LOGIN)
        )
    elif match.url_name == "account_reset_password":
        context["telegram_password_reset"] = auth_session_payload(
            ensure_auth_session(request, TelegramAuthSession.PURPOSE_RESET)
        )
    return context


def _active_session_by_token(token: str, purpose: str) -> TelegramAuthSession:
    auth_session = (
        TelegramAuthSession.objects.select_related("telegram_account", "user")
        .filter(token=(token or "").strip(), purpose=purpose)
        .first()
    )
    if not auth_session or not auth_session.is_active:
        raise ValidationError("Telegram session expired. Open the bot again.")
    return auth_session


def _active_session_for_any_purpose(token: str) -> TelegramAuthSession:
    last_error: ValidationError | None = None
    for purpose in (
        TelegramAuthSession.PURPOSE_SIGNUP,
        TelegramAuthSession.PURPOSE_LOGIN,
        TelegramAuthSession.PURPOSE_LINK,
        TelegramAuthSession.PURPOSE_RESET,
    ):
        try:
            return _active_session_by_token(token, purpose)
        except ValidationError as exc:
            last_error = exc
    raise last_error or ValidationError("Telegram session expired. Open the bot again.")


def _validate_code(auth_session: TelegramAuthSession, code: str) -> None:
    if not auth_session.telegram_account_id:
        raise ValidationError("Open the Telegram bot and press Start first.")
    if not auth_session.has_live_code:
        raise ValidationError("Telegram code expired. Start the bot again to get a new code.")
    if not check_password((code or "").strip(), auth_session.code_hash):
        raise ValidationError("Incorrect Telegram code.")


def validate_signup_session(token: str, code: str) -> TelegramAuthSession:
    auth_session = _active_session_by_token(token, TelegramAuthSession.PURPOSE_SIGNUP)
    _validate_code(auth_session, code)
    if auth_session.telegram_account and auth_session.telegram_account.user_id:
        raise ValidationError("This Telegram account is already linked. Use Telegram login instead.")
    auth_session.verified_at = timezone.now()
    auth_session.save(update_fields=["verified_at", "updated_at"])
    return auth_session


def _recover_signup_user(telegram_account: TelegramAccount):
    signup_session = (
        TelegramAuthSession.objects.select_related("user")
        .filter(
            purpose=TelegramAuthSession.PURPOSE_SIGNUP,
            telegram_account=telegram_account,
            consumed_at__isnull=False,
            verified_at__isnull=False,
        )
        .order_by("-consumed_at")
        .first()
    )
    if not signup_session:
        return None
    if signup_session.user_id:
        return signup_session.user

    anchor = signup_session.consumed_at or signup_session.verified_at or telegram_account.linked_at
    if not anchor:
        return None

    candidates = list(
        get_user_model()
        .objects.filter(
            is_active=True,
            telegram_account__isnull=True,
            date_joined__gte=anchor - timedelta(seconds=10),
            date_joined__lte=anchor + timedelta(seconds=10),
        )
        .order_by("date_joined")[:2]
    )
    if len(candidates) != 1:
        return None

    signup_session.user = candidates[0]
    signup_session.save(update_fields=["user", "updated_at"])
    return candidates[0]


def complete_signup(request, token: str, user) -> TelegramAccount:
    auth_session = _active_session_by_token(token, TelegramAuthSession.PURPOSE_SIGNUP)
    if not auth_session.telegram_account_id:
        raise ValidationError("Telegram account not found for this session.")
    if not auth_session.verified_at:
        raise ValidationError("Enter the Telegram code from the bot first.")
    telegram_account = auth_session.telegram_account
    if telegram_account.user_id and telegram_account.user_id != user.id:
        raise ValidationError("This Telegram account is already linked to another user.")
    telegram_account.user = user
    if telegram_account.linked_at is None:
        telegram_account.linked_at = timezone.now()
    telegram_account.save(update_fields=["user", "linked_at", "updated_at"])
    auth_session.user = user
    auth_session.consumed_at = timezone.now()
    auth_session.save(update_fields=["user", "consumed_at", "updated_at"])
    _clear_flow_session(request, TelegramAuthSession.PURPOSE_SIGNUP)
    return telegram_account


def complete_login(request, token: str, code: str):
    auth_session = _active_session_by_token(token, TelegramAuthSession.PURPOSE_LOGIN)
    _validate_code(auth_session, code)
    telegram_account = auth_session.telegram_account
    if telegram_account and not telegram_account.user_id:
        recovered_user = _recover_signup_user(telegram_account)
        if recovered_user:
            telegram_account.user = recovered_user
            if telegram_account.linked_at is None:
                telegram_account.linked_at = timezone.now()
            telegram_account.save(update_fields=["user", "linked_at", "updated_at"])
    if not telegram_account or not telegram_account.user_id:
        raise ValidationError("This Telegram account is not linked yet. Sign up first.")
    auth_session.verified_at = timezone.now()
    auth_session.consumed_at = timezone.now()
    auth_session.save(update_fields=["verified_at", "consumed_at", "updated_at"])
    _clear_flow_session(request, TelegramAuthSession.PURPOSE_LOGIN)
    auth_login(
        request,
        telegram_account.user,
        backend="django.contrib.auth.backends.ModelBackend",
    )
    return telegram_account.user


def complete_password_reset(request, token: str, code: str, password1: str, password2: str):
    auth_session = _active_session_by_token(token, TelegramAuthSession.PURPOSE_RESET)
    _validate_code(auth_session, code)
    telegram_account = auth_session.telegram_account
    if telegram_account and not telegram_account.user_id:
        recovered_user = _recover_signup_user(telegram_account)
        if recovered_user:
            telegram_account.user = recovered_user
            if telegram_account.linked_at is None:
                telegram_account.linked_at = timezone.now()
            telegram_account.save(update_fields=["user", "linked_at", "updated_at"])
    if not telegram_account or not telegram_account.user_id:
        raise ValidationError("This Telegram account is not linked yet. Use email reset or sign up first.")

    form = SetPasswordForm(
        user=telegram_account.user,
        data={
            "new_password1": password1,
            "new_password2": password2,
        },
    )
    if not form.is_valid():
        error_messages = []
        for errors in form.errors.values():
            error_messages.extend(errors)
        raise ValidationError(" ".join(str(message) for message in error_messages))

    form.save()
    auth_session.verified_at = timezone.now()
    auth_session.consumed_at = timezone.now()
    auth_session.save(update_fields=["verified_at", "consumed_at", "updated_at"])
    _clear_flow_session(request, TelegramAuthSession.PURPOSE_RESET)
    auth_login(
        request,
        telegram_account.user,
        backend="django.contrib.auth.backends.ModelBackend",
    )
    return telegram_account.user


def complete_dashboard_link(request, user, token: str, code: str) -> TelegramAccount:
    auth_session = _active_session_by_token(token, TelegramAuthSession.PURPOSE_LINK)
    if auth_session.user_id != user.id:
        raise ValidationError("Telegram link session mismatch. Open the dashboard again.")
    _validate_code(auth_session, code)
    telegram_account = auth_session.telegram_account
    if telegram_account is None:
        raise ValidationError("Telegram account not found for this session.")
    if telegram_account.user_id and telegram_account.user_id != user.id:
        raise ValidationError("This Telegram account is already linked to another user.")
    previous_link = TelegramAccount.objects.filter(user=user).exclude(pk=telegram_account.pk).first()
    if previous_link:
        previous_link.user = None
        previous_link.save(update_fields=["user", "updated_at"])
    telegram_account.user = user
    if telegram_account.linked_at is None:
        telegram_account.linked_at = timezone.now()
    telegram_account.save(update_fields=["user", "linked_at", "updated_at"])
    auth_session.verified_at = timezone.now()
    auth_session.consumed_at = timezone.now()
    auth_session.save(update_fields=["verified_at", "consumed_at", "updated_at"])
    _clear_flow_session(request, TelegramAuthSession.PURPOSE_LINK)
    return telegram_account


def unlink_dashboard_account(user) -> bool:
    telegram_account = TelegramAccount.objects.filter(user=user).first()
    if not telegram_account:
        return False
    telegram_account.user = None
    telegram_account.save(update_fields=["user", "updated_at"])
    return True


def linked_accounts_queryset(queryset=None):
    base = (queryset if queryset is not None else TelegramAccount.objects.all()).filter(user__isnull=False)
    return base.order_by("pk")


def verified_listings_queryset():
    return RentalListing.objects.filter(
        status=RentalListing.STATUS_ACCEPTED,
        verified_owner=True,
    ).select_related("owner").prefetch_related("photos")


def pick_random_verified_listing() -> RentalListing:
    ids = list(verified_listings_queryset().values_list("pk", flat=True))
    if not ids:
        raise ValidationError("Verified listing topilmadi. Avval tasdiqlangan uy bo'lishi kerak.")
    random_id = ids[randrange(len(ids))]
    return verified_listings_queryset().get(pk=random_id)


def _public_origin(request) -> str:
    preferred_host = request.get_host() if request is not None else ""
    scheme = "https" if request is not None and request.is_secure() else "http"
    raw_host = preferred_host.split(":", 1)[0]
    local_hosts = [item.strip() for item in getattr(settings, "LOCAL_HOSTS", ["127.0.0.1", "localhost"])]
    if not raw_host or raw_host in local_hosts:
        host_candidates = list(getattr(settings, "TAILSCALE_HOSTS", [])) + list(getattr(settings, "TAILSCALE_IPS", []))
        raw_host = host_candidates[0] if host_candidates else (raw_host or "127.0.0.1")
        port = (getattr(settings, "APP_PORT", "") or "").strip()
        if port:
            return f"http://{raw_host}:{port}"
        return f"http://{raw_host}"
    parsed = urlsplit(f"{scheme}://{preferred_host}")
    return f"{parsed.scheme}://{parsed.netloc}"


def listing_public_url(listing: RentalListing, request) -> str:
    path = reverse("listing_detail", args=[listing.pk])
    if request is None:
        return path
    return f"{_public_origin(request)}{path}"


def _listing_photo_payload(listing: RentalListing):
    photo = listing.photos.first()
    if photo:
        if photo.image_data and photo.image_content_type:
            return {
                "photo": bytes(photo.image_data),
                "filename": photo.image_name or "listing.jpg",
                "content_type": photo.image_content_type,
            }
        if photo.image:
            try:
                with photo.image.open("rb") as fh:
                    return {
                        "photo": fh.read(),
                        "filename": photo.image_name or Path(photo.image.name).name or "listing.jpg",
                        "content_type": photo.image_content_type or "image/jpeg",
                    }
            except OSError:
                pass
        if photo.url.startswith(("http://", "https://")):
            return {"photo": photo.url}

    if listing.photo_data and listing.photo_content_type:
        return {
            "photo": bytes(listing.photo_data),
            "filename": listing.photo_name or "listing.jpg",
            "content_type": listing.photo_content_type,
        }
    if listing.photo_url.startswith(("http://", "https://")):
        return {"photo": listing.photo_url}
    return None


def listing_caption(listing: RentalListing, request) -> tuple[str, dict[str, object]]:
    owner_name = escape(getattr(listing.owner, "first_name", "") or getattr(listing.owner, "username", "") or "Owner")
    lines = [
        "🏠 <b>Verified listing</b>",
        escape(listing.title),
        "",
        f"📍 {escape(listing.district)}",
        f"💵 ${listing.price}",
        f"🛏 {listing.rooms} xona • 📐 {listing.area} m²",
    ]
    if listing.floor_label:
        lines.append(f"🏢 {escape(listing.floor_label)}-etaj")
    lines.append(f"✅ Owner: {owner_name}")
    lines.append("")
    lines.append("Saytdagi to'liq e'lonni oching.")
    text = "\n".join(lines)
    markup = {
        "inline_keyboard": [
            [
                {
                    "text": "E'lonni ko'rish",
                    "url": listing_public_url(listing, request),
                }
            ]
        ]
    }
    return text, markup


def admin_message_payload(message: str) -> tuple[str, dict[str, object] | None]:
    clean_message = (message or "").strip()
    if not clean_message:
        raise ValidationError("Telegram xabari bo'sh bo'lmasligi kerak.")
    text = f"📣 <b>HomeRentUz admin xabari</b>\n\n{escape(clean_message)}"
    return text, None


def _deliver_message_to_account(account: TelegramAccount, text: str, *, parse_mode: str | None = None, reply_markup=None):
    result = send_message(
        account.chat_id,
        text,
        parse_mode=parse_mode,
        reply_markup=reply_markup,
    )
    return int(result.get("message_id") or 0) or None


def _deliver_listing_to_account(account: TelegramAccount, listing: RentalListing, request) -> int | None:
    caption, markup = listing_caption(listing, request)
    photo_payload = _listing_photo_payload(listing)
    if photo_payload:
        result = send_photo(
            account.chat_id,
            photo=photo_payload["photo"],
            caption=caption,
            parse_mode="HTML",
            reply_markup=markup,
            filename=photo_payload.get("filename", "listing.jpg"),
            content_type=photo_payload.get("content_type"),
        )
    else:
        result = send_message(
            account.chat_id,
            caption,
            parse_mode="HTML",
            reply_markup=markup,
        )
    return int(result.get("message_id") or 0) or None


def _broadcast_to_accounts(
    *,
    kind: str,
    accounts,
    created_by,
    listing: RentalListing | None = None,
    message: str = "",
    is_random_listing: bool = False,
    request=None,
) -> TelegramBroadcastSummary:
    recipients = list(linked_accounts_queryset(accounts))
    if not recipients:
        raise ValidationError("Bog'langan Telegram userlar topilmadi.")

    broadcast = TelegramBroadcast.objects.create(
        created_by=created_by if getattr(created_by, "is_authenticated", False) else None,
        kind=kind,
        listing=listing,
        message=message,
        is_random_listing=is_random_listing,
        audience_count=len(recipients),
    )

    sent_count = 0
    failed_count = 0
    if kind == TelegramBroadcast.KIND_MESSAGE:
        payload_text, reply_markup = admin_message_payload(message)
    else:
        payload_text, reply_markup = "", None

    for account in recipients:
        try:
            if kind == TelegramBroadcast.KIND_LISTING and listing is not None:
                message_id = _deliver_listing_to_account(account, listing, request)
            else:
                message_id = _deliver_message_to_account(
                    account,
                    payload_text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                )
            TelegramDeliveryLog.objects.create(
                broadcast=broadcast,
                account=account,
                status=TelegramDeliveryLog.STATUS_SENT,
                telegram_message_id=message_id,
            )
            sent_count += 1
        except (TelegramClientError, ValidationError, OSError) as exc:
            TelegramDeliveryLog.objects.create(
                broadcast=broadcast,
                account=account,
                status=TelegramDeliveryLog.STATUS_FAILED,
                error_message=str(exc)[:255],
            )
            failed_count += 1

    broadcast.sent_count = sent_count
    broadcast.failed_count = failed_count
    broadcast.completed_at = timezone.now()
    broadcast.save(update_fields=["sent_count", "failed_count", "completed_at"])
    return TelegramBroadcastSummary(
        recipient_count=len(recipients),
        sent_count=sent_count,
        failed_count=failed_count,
        broadcast_id=broadcast.pk,
    )


def send_admin_message_to_accounts(*, accounts, message: str, created_by) -> TelegramBroadcastSummary:
    return _broadcast_to_accounts(
        kind=TelegramBroadcast.KIND_MESSAGE,
        accounts=accounts,
        created_by=created_by,
        message=message,
    )


def send_listing_to_accounts(*, listing: RentalListing, accounts, created_by, request) -> TelegramBroadcastSummary:
    if listing.status != RentalListing.STATUS_ACCEPTED or not listing.verified_owner:
        raise ValidationError("Faqat accepted va verified listing Telegram promo bo'la oladi.")
    return _broadcast_to_accounts(
        kind=TelegramBroadcast.KIND_LISTING,
        accounts=accounts,
        created_by=created_by,
        listing=listing,
        request=request,
    )


def send_random_verified_listing_to_accounts(*, accounts, created_by, request) -> TelegramBroadcastSummary:
    listing = pick_random_verified_listing()
    return _broadcast_to_accounts(
        kind=TelegramBroadcast.KIND_LISTING,
        accounts=accounts,
        created_by=created_by,
        listing=listing,
        is_random_listing=True,
        request=request,
    )


def upsert_telegram_account(from_user: dict[str, object], chat_id: int) -> TelegramAccount:
    telegram_account, _ = TelegramAccount.objects.get_or_create(
        telegram_user_id=int(from_user["id"]),
        defaults={"chat_id": chat_id},
    )
    telegram_account.chat_id = chat_id
    telegram_account.username = (from_user.get("username") or "")[:150]
    telegram_account.first_name = (from_user.get("first_name") or "")[:150]
    telegram_account.last_name = (from_user.get("last_name") or "")[:150]
    telegram_account.language_code = (from_user.get("language_code") or "")[:32]
    telegram_account.save(
        update_fields=[
            "chat_id",
            "username",
            "first_name",
            "last_name",
            "language_code",
            "updated_at",
        ]
    )
    return telegram_account


def handle_start_command(chat_id: int, from_user: dict[str, object], token: str | None) -> TelegramBotReply:
    if not token:
        username = bot_username()
        if not username:
            return TelegramBotReply(
                "Bot hali sozlanmagan. Sayt adminidan TELEGRAM_BOT_USERNAME va tokenni ulashni so'rang."
            )
        return TelegramBotReply(
            "Saytdagi Telegram tugmasidan kirib, /start bilan oching. Shunda sizga web uchun tasdiqlash kodi yuboraman."
        )

    auth_session = _active_session_for_any_purpose(token)

    telegram_account = upsert_telegram_account(from_user, chat_id)

    if auth_session.purpose == TelegramAuthSession.PURPOSE_SIGNUP and telegram_account.user_id:
        return TelegramBotReply(
            "Bu Telegram akkaunt allaqachon saytga ulangan. Web'da Telegram orqali login qiling."
        )
    if auth_session.purpose == TelegramAuthSession.PURPOSE_LOGIN and not telegram_account.user_id:
        return TelegramBotReply(
            "Bu Telegram akkaunt hali saytga ulanmagan. Avval web'da ro'yxatdan o'ting."
        )
    if auth_session.purpose == TelegramAuthSession.PURPOSE_RESET and not telegram_account.user_id:
        recovered_user = _recover_signup_user(telegram_account)
        if recovered_user:
            telegram_account = TelegramAccount.objects.get(pk=telegram_account.pk)
        if not telegram_account.user_id:
            return TelegramBotReply(
                "Bu Telegram akkaunt hali saytga ulanmagan. Email reset yoki avval ro'yxatdan o'tishdan foydalaning."
            )
    if auth_session.purpose == TelegramAuthSession.PURPOSE_LINK and auth_session.user_id and telegram_account.user_id and telegram_account.user_id != auth_session.user_id:
        return TelegramBotReply("Bu Telegram akkaunt boshqa foydalanuvchiga ulangan.")

    code = _new_login_code()
    now = timezone.now()
    auth_session.telegram_account = telegram_account
    auth_session.code_hash = make_password(code)
    auth_session.code_sent_at = now
    auth_session.code_expires_at = now + code_ttl()
    auth_session.verified_at = None
    auth_session.save(
        update_fields=[
            "telegram_account",
            "code_hash",
            "code_sent_at",
            "code_expires_at",
            "verified_at",
            "updated_at",
        ]
    )

    account_label = telegram_account.display_name
    return TelegramBotReply(
        text=(
            f"<code>{escape(code)}</code>\n\n"
            f"Salom, {escape(account_label)}.\n"
            f"HomeRentUz tasdiqlash kodi tayyor.\n"
            f"Yuqoridagi kodni bosing yoki pastdagi tugma bilan nusxalang.\n"
            f"Kodni 5 daqiqa ichida web sahifaga kiriting."
        ),
        parse_mode="HTML",
        reply_markup={
            "inline_keyboard": [
                [
                    {
                        "text": "Kodni nusxalash",
                        "copy_text": {"text": code},
                    }
                ]
            ]
        },
    )
