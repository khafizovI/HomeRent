from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils import timezone

from telegram_bot.services import linked_accounts_queryset, send_listing_to_accounts

from .models import (
    ComplaintReport,
    Conversation,
    ListingPhoto,
    Message,
    ModerationAuditLog,
    OwnerVerificationDocument,
    Profile,
    PromotionPlan,
    RentalListing,
    ListingPromotion,
    SupportMessage,
    SupportThread,
    UserComment,
    ViewingRequest,
    Wish,
)


def _log_action(actor, action, note="", listing=None):
    ModerationAuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        note=note,
        listing=listing,
    )


class ListingPhotoInline(admin.TabularInline):
    model = ListingPhoto
    extra = 0
    fields = (
        "image",
        "image_name",
        "uploaded_at",
    )
    readonly_fields = ("image_name", "uploaded_at")


@admin.register(PromotionPlan)
class PromotionPlanAdmin(admin.ModelAdmin):
    list_display = ("name", "duration_days", "price_uzs", "tier_rank", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(ListingPromotion)
class ListingPromotionAdmin(admin.ModelAdmin):
    list_display = ("listing", "plan_name", "owner", "status", "tier_rank", "started_at", "ends_at")
    list_filter = ("status", "tier_rank", "created_at")
    search_fields = ("listing__title", "owner__email", "plan_name")
    autocomplete_fields = ("listing", "owner", "plan")
    readonly_fields = ("created_at", "updated_at")


class SupportMessageInline(admin.StackedInline):
    model = SupportMessage
    extra = 0
    can_delete = False
    fields = ("sender", "body", "created_at", "is_read")
    readonly_fields = ("sender", "body", "created_at", "is_read")


@admin.register(RentalListing)
class RentalListingAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "owner",
        "district",
        "price",
        "rooms",
        "view_count",
        "floor_overview",
        "status",
        "verified_owner",
        "reviewed_by",
        "reviewed_at",
        "created_at",
    )
    list_filter = ("status", "district", "verified_owner", "created_at")
    search_fields = ("title", "district", "metro", "contact", "email")
    actions = (
        "mark_accepted",
        "mark_declined",
        "send_verified_listing_promo",
    )
    list_select_related = ("owner", "reviewed_by")
    date_hierarchy = "created_at"
    readonly_fields = ("created_at", "reviewed_at")
    autocomplete_fields = ("owner", "reviewed_by")
    inlines = [ListingPhotoInline]
    fieldsets = (
        (
            "Listing",
            {
                "fields": (
                    "title",
                    "owner",
                    "district",
                    "metro",
                    "location",
                    "latitude",
                    "longitude",
                    "price",
                    "area",
                    "rooms",
                    "total_floors",
                    "floor",
                    "description",
                    "contact",
                    "email",
                )
            },
        ),
        (
            "Moderation",
            {
                "fields": (
                    "status",
                    "verified_owner",
                    "owner_verification_note",
                    "moderation_note",
                    "reviewed_by",
                    "reviewed_at",
                )
            },
        ),
        ("Meta", {"fields": ("created_at",)}),
    )

    def save_model(self, request, obj, form, change):
        action = ""
        if "status" in form.changed_data or "verified_owner" in form.changed_data:
            obj.reviewed_by = request.user
            obj.reviewed_at = timezone.now()
        if "status" in form.changed_data:
            action = {
                RentalListing.STATUS_ACCEPTED: ModerationAuditLog.ACTION_LISTING_ACCEPTED,
                RentalListing.STATUS_DECLINED: ModerationAuditLog.ACTION_LISTING_DECLINED,
                RentalListing.STATUS_PENDING: ModerationAuditLog.ACTION_LISTING_PENDING,
            }.get(obj.status, "")
        elif "verified_owner" in form.changed_data:
            action = (
                ModerationAuditLog.ACTION_OWNER_VERIFIED
                if obj.verified_owner
                else ModerationAuditLog.ACTION_OWNER_UNVERIFIED
            )
        super().save_model(request, obj, form, change)
        if action:
            _log_action(
                request.user,
                action,
                note=obj.moderation_note or obj.owner_verification_note,
                listing=obj,
            )

    def floor_overview(self, obj):
        return obj.floor_label or "-"

    floor_overview.short_description = "Floor"

    def get_actions(self, request):
        actions = super().get_actions(request)
        allowed = {"delete_selected", "mark_accepted", "mark_declined", "send_verified_listing_promo"}
        return {name: value for name, value in actions.items() if name in allowed}

    @admin.action(description="Mark as accepted")
    def mark_accepted(self, request, queryset):
        items = list(queryset)
        updated = queryset.update(status=RentalListing.STATUS_ACCEPTED, reviewed_by=request.user, reviewed_at=timezone.now())
        for item in items:
            _log_action(request.user, ModerationAuditLog.ACTION_LISTING_ACCEPTED, listing=item)
        self.message_user(request, f"{updated} listing(s) accepted.")

    @admin.action(description="Mark as declined")
    def mark_declined(self, request, queryset):
        items = list(queryset)
        updated = queryset.update(status=RentalListing.STATUS_DECLINED, reviewed_by=request.user, reviewed_at=timezone.now())
        for item in items:
            _log_action(request.user, ModerationAuditLog.ACTION_LISTING_DECLINED, listing=item)
        self.message_user(request, f"{updated} listing(s) declined.")

    @admin.action(description="Send verified listing promo to all linked Telegram users")
    def send_verified_listing_promo(self, request, queryset):
        recipients = linked_accounts_queryset()
        if not recipients.exists():
            self.message_user(request, "Bog'langan Telegram userlar topilmadi.", level=messages.ERROR)
            return

        eligible = list(
            queryset.filter(
                status=RentalListing.STATUS_ACCEPTED,
                verified_owner=True,
            )
            .select_related("owner")
            .prefetch_related("photos")
        )
        if not eligible:
            self.message_user(
                request,
                "Faqat accepted va verified listing Telegram promo bo'la oladi.",
                level=messages.ERROR,
            )
            return

        sent_promos = 0
        warnings = 0
        for listing in eligible:
            try:
                summary = send_listing_to_accounts(
                    listing=listing,
                    accounts=recipients,
                    created_by=request.user,
                    request=request,
                )
            except ValidationError as exc:
                warnings += 1
                self.message_user(request, f"{listing.title}: {exc}", level=messages.WARNING)
                continue
            sent_promos += 1
            if summary.failed_count:
                warnings += 1

        if sent_promos:
            level = messages.SUCCESS if warnings == 0 else messages.WARNING
            self.message_user(
                request,
                f"{sent_promos} ta listing Telegram promo sifatida yuborildi.",
                level=level,
            )

    @admin.action(description="Move back to pending")
    def mark_pending(self, request, queryset):
        items = list(queryset)
        updated = queryset.update(status=RentalListing.STATUS_PENDING, reviewed_by=request.user, reviewed_at=timezone.now())
        for item in items:
            _log_action(request.user, ModerationAuditLog.ACTION_LISTING_PENDING, listing=item)
        self.message_user(request, f"{updated} listing(s) set to pending.")

    @admin.action(description="Mark owner as verified")
    def mark_owner_verified(self, request, queryset):
        items = list(queryset)
        updated = queryset.update(verified_owner=True, reviewed_by=request.user, reviewed_at=timezone.now())
        for item in items:
            _log_action(request.user, ModerationAuditLog.ACTION_OWNER_VERIFIED, listing=item)
        self.message_user(request, f"{updated} listing(s) marked owner verified.")

    @admin.action(description="Remove owner verification")
    def mark_owner_unverified(self, request, queryset):
        items = list(queryset)
        updated = queryset.update(verified_owner=False, reviewed_by=request.user, reviewed_at=timezone.now())
        for item in items:
            _log_action(request.user, ModerationAuditLog.ACTION_OWNER_UNVERIFIED, listing=item)
        self.message_user(request, f"{updated} listing(s) marked owner unverified.")


@admin.register(UserComment)
class UserCommentAdmin(admin.ModelAdmin):
    list_display = ("name_display", "message_preview", "created_at")
    search_fields = ("name", "message")
    list_filter = ("created_at",)
    readonly_fields = ("created_at",)

    def name_display(self, obj):
        return obj.name or "Anonymous"

    name_display.short_description = "Name"

    def message_preview(self, obj):
        return (obj.message or "")[:80]

    message_preview.short_description = "Comment"


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "listing", "owner", "renter", "last_message_at", "created_at")
    list_filter = ("created_at", "last_message_at")
    search_fields = ("listing__title", "owner__email", "renter__email")
    autocomplete_fields = ("listing", "owner", "renter")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "sender", "created_at", "is_read")
    list_filter = ("is_read", "created_at")
    search_fields = ("body", "sender__email", "conversation__listing__title")
    autocomplete_fields = ("conversation", "sender")


@admin.register(SupportThread)
class SupportThreadAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "admin", "updated_at", "created_at")
    list_filter = ("updated_at", "created_at")
    search_fields = ("user__email", "user__username", "admin__email", "admin__username")
    autocomplete_fields = ("user", "admin")
    readonly_fields = ("created_at", "updated_at")
    inlines = [SupportMessageInline]
    change_form_template = "admin/rentals/supportthread/change_form.html"

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "<path:object_id>/reply/",
                self.admin_site.admin_view(self.reply_view),
                name="rentals_supportthread_reply",
            ),
        ]
        return custom_urls + urls

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra_context = extra_context or {}
        extra_context["reply_url"] = reverse("admin:rentals_supportthread_reply", args=[object_id])
        return super().change_view(request, object_id, form_url, extra_context=extra_context)

    def reply_view(self, request, object_id):
        if request.method != "POST":
            return redirect(reverse("admin:rentals_supportthread_change", args=[object_id]))
        thread = get_object_or_404(SupportThread, pk=object_id)
        body = (request.POST.get("reply_message", "") or "").strip()
        if not body:
            self.message_user(request, "Reply message cannot be empty.", level=messages.ERROR)
            return redirect(reverse("admin:rentals_supportthread_change", args=[thread.pk]))
        if thread.admin_id is None:
            thread.admin = request.user
        SupportMessage.objects.create(thread=thread, sender=request.user, body=body[:2000])
        update_fields = ["updated_at"]
        if thread.admin_id == request.user.id:
            update_fields.append("admin")
        thread.save(update_fields=update_fields)
        self.message_user(request, "Support reply sent.", level=messages.SUCCESS)
        return redirect(reverse("admin:rentals_supportthread_change", args=[thread.pk]))


@admin.register(SupportMessage)
class SupportMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "thread", "sender", "created_at", "is_read")
    list_filter = ("is_read", "created_at")
    search_fields = ("body", "sender__email", "thread__user__email", "thread__admin__email")
    autocomplete_fields = ("thread", "sender")


@admin.register(ViewingRequest)
class ViewingRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "listing", "requester", "requested_for", "status", "created_at")
    list_filter = ("status", "requested_for", "created_at")
    search_fields = ("listing__title", "requester__email", "note", "owner_response")
    autocomplete_fields = ("listing", "requester")


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user",)
    search_fields = ("user__email", "user__username")
    autocomplete_fields = ("user",)


@admin.register(Wish)
class WishAdmin(admin.ModelAdmin):
    list_display = ("user", "listing", "created_at")
    search_fields = ("user__email", "listing__title")
    autocomplete_fields = ("user", "listing")


@admin.register(OwnerVerificationDocument)
class OwnerVerificationDocumentAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "listing", "document_type", "status", "reviewed_by", "created_at")
    list_filter = ("status", "document_type", "created_at")
    search_fields = ("user__email", "listing__title", "note", "admin_note")
    autocomplete_fields = ("user", "listing", "reviewed_by")
    actions = ("mark_approved", "mark_rejected")
    readonly_fields = ("created_at", "reviewed_at")

    @admin.action(description="Approve verification document")
    def mark_approved(self, request, queryset):
        documents = list(queryset.select_related("listing", "user"))
        updated = queryset.update(
            status=OwnerVerificationDocument.STATUS_APPROVED,
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        for document in documents:
            listings = (
                RentalListing.objects.filter(owner=document.user)
                if document.listing_id is None
                else RentalListing.objects.filter(pk=document.listing_id)
            )
            listings.update(
                verified_owner=True,
                owner_verification_note=document.admin_note or "Verification approved.",
                reviewed_by=request.user,
                reviewed_at=timezone.now(),
            )
            for listing in listings:
                _log_action(request.user, ModerationAuditLog.ACTION_VERIFICATION_APPROVED, note=document.admin_note, listing=listing)
        self.message_user(request, f"{updated} verification document(s) approved.")

    @admin.action(description="Reject verification document")
    def mark_rejected(self, request, queryset):
        documents = list(queryset.select_related("listing"))
        updated = queryset.update(
            status=OwnerVerificationDocument.STATUS_REJECTED,
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        for document in documents:
            _log_action(
                request.user,
                ModerationAuditLog.ACTION_VERIFICATION_REJECTED,
                note=document.admin_note,
                listing=document.listing,
            )
        self.message_user(request, f"{updated} verification document(s) rejected.")


@admin.register(ComplaintReport)
class ComplaintReportAdmin(admin.ModelAdmin):
    list_display = ("id", "listing", "reported_user", "reporter", "category", "status", "reviewed_by", "created_at")
    list_filter = ("status", "category", "created_at")
    search_fields = ("listing__title", "reporter__email", "reported_user__email", "message", "admin_note")
    autocomplete_fields = ("listing", "reporter", "reported_user", "reviewed_by")
    actions = ("mark_in_review", "mark_resolved", "mark_rejected")
    readonly_fields = ("created_at", "reviewed_at")

    def _update_reports(self, request, queryset, status):
        reports = list(queryset.select_related("listing"))
        updated = queryset.update(status=status, reviewed_by=request.user, reviewed_at=timezone.now())
        for report in reports:
            _log_action(
                request.user,
                ModerationAuditLog.ACTION_REPORT_UPDATED,
                note=f"{status}: {report.admin_note}".strip(": "),
                listing=report.listing,
            )
        return updated

    @admin.action(description="Move report to in review")
    def mark_in_review(self, request, queryset):
        updated = self._update_reports(request, queryset, ComplaintReport.STATUS_IN_REVIEW)
        self.message_user(request, f"{updated} report(s) moved to in review.")

    @admin.action(description="Resolve report")
    def mark_resolved(self, request, queryset):
        updated = self._update_reports(request, queryset, ComplaintReport.STATUS_RESOLVED)
        self.message_user(request, f"{updated} report(s) resolved.")

    @admin.action(description="Reject report")
    def mark_rejected(self, request, queryset):
        updated = self._update_reports(request, queryset, ComplaintReport.STATUS_REJECTED)
        self.message_user(request, f"{updated} report(s) rejected.")


@admin.register(ModerationAuditLog)
class ModerationAuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "listing", "actor", "note")
    list_filter = ("action", "created_at")
    search_fields = ("listing__title", "actor__email", "note")
    autocomplete_fields = ("listing", "actor")
    readonly_fields = ("created_at",)
