from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from .views import _lang, _texts
from .models import ComplaintReport, OwnerVerificationDocument, Profile, RentalListing, SupportMessage, ViewingRequest
from .utils import display_name_for_user
from telegram_bot.services import build_auth_context

User = get_user_model()


def _admin_dashboard_context(request):
    match = getattr(request, "resolver_match", None)
    user = getattr(request, "user", None)
    if not user or not getattr(user, "is_authenticated", False) or not getattr(user, "is_staff", False):
        return {}
    if not match or match.app_name != "admin" or match.url_name != "index":
        return {}

    end_date = timezone.localdate()
    start_date = end_date - timedelta(days=13)
    signup_rows = (
        User.objects.filter(date_joined__date__gte=start_date, date_joined__date__lte=end_date)
        .annotate(day=TruncDate("date_joined"))
        .values("day")
        .annotate(total=Count("id"))
        .order_by("day")
    )
    counts_by_day = {row["day"]: row["total"] for row in signup_rows}
    days = [start_date + timedelta(days=index) for index in range(14)]
    signup_labels = [day.strftime("%d %b") for day in days]
    signup_values = [counts_by_day.get(day, 0) for day in days]

    pending_listings_count = RentalListing.objects.filter(status=RentalListing.STATUS_PENDING).count()
    open_reports_count = ComplaintReport.objects.filter(
        status__in=[ComplaintReport.STATUS_OPEN, ComplaintReport.STATUS_IN_REVIEW]
    ).count()
    pending_docs_count = OwnerVerificationDocument.objects.filter(
        status=OwnerVerificationDocument.STATUS_PENDING
    ).count()
    support_backlog_count = SupportMessage.objects.filter(
        is_read=False,
        sender__is_staff=False,
    ).count()

    top_viewed_listings = [
        {
            "title": listing.title,
            "owner_name": display_name_for_user(listing.owner) if listing.owner_id else "Unassigned",
            "district": listing.district,
            "view_count": listing.view_count,
        }
        for listing in RentalListing.objects.select_related("owner")
        .filter(status=RentalListing.STATUS_ACCEPTED)
        .order_by("-view_count", "-created_at")[:4]
    ]
    viewing_queue = [
        {
            "listing_title": item.listing.title,
            "requester_name": display_name_for_user(item.requester),
            "requested_for": timezone.localtime(item.requested_for),
        }
        for item in ViewingRequest.objects.select_related("listing", "requester")
        .filter(status=ViewingRequest.STATUS_PENDING)
        .order_by("requested_for", "-created_at")[:4]
    ]

    return {
        "admin_signup_labels": signup_labels,
        "admin_signup_values": signup_values,
        "admin_signup_total_users": User.objects.count(),
        "admin_signup_today": signup_values[-1] if signup_values else 0,
        "admin_signup_this_week": sum(signup_values[-7:]) if signup_values else 0,
        "admin_pending_listings_count": pending_listings_count,
        "admin_open_reports_count": open_reports_count,
        "admin_pending_docs_count": pending_docs_count,
        "admin_support_backlog_count": support_backlog_count,
        "admin_top_viewed_listings": top_viewed_listings,
        "admin_viewing_queue": viewing_queue,
    }


def common(request):
    """
    Provide language-aware context so shared templates (incl. auth) get translations.
    """
    lang = _lang(request)
    avatar_url = ""
    user = getattr(request, "user", None)
    if user and getattr(user, "is_authenticated", False):
        try:
            profile = Profile.objects.select_related("user").filter(user=user).first()
            if profile and profile.avatar:
                avatar_url = profile.avatar.url
        except Exception:
            avatar_url = ""
    context = {
        "lang": lang,
        "lang_query": f"?lang={lang}",
        "path": request.path,
        "t": _texts(lang),
        "user_avatar_url": avatar_url,
    }
    context.update(build_auth_context(request))
    context.update(_admin_dashboard_context(request))
    return context
