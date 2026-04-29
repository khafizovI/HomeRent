from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse

from .models import (
    TelegramAccount,
    TelegramAuthSession,
    TelegramBroadcast,
    TelegramDeliveryLog,
)
from .services import (
    send_admin_message_to_accounts,
    send_random_verified_listing_to_accounts,
)


class TelegramAdminMessageForm(forms.Form):
    message = forms.CharField(
        label="Telegram message",
        max_length=4000,
        widget=forms.Textarea(attrs={"rows": 7, "placeholder": "Admin announcement or support text..."}),
    )


@admin.register(TelegramAccount)
class TelegramAccountAdmin(admin.ModelAdmin):
    list_display = ("display_name", "user", "telegram_user_id", "chat_id", "linked_at", "updated_at")
    search_fields = ("username", "first_name", "last_name", "telegram_user_id", "chat_id", "user__email")
    readonly_fields = ("created_at", "updated_at", "linked_at")
    actions = ("send_admin_message", "send_random_verified_listing")

    @admin.action(description="Send admin message to selected Telegram users")
    def send_admin_message(self, request, queryset):
        if "apply" in request.POST:
            form = TelegramAdminMessageForm(request.POST)
            if form.is_valid():
                try:
                    summary = send_admin_message_to_accounts(
                        accounts=queryset,
                        message=form.cleaned_data["message"],
                        created_by=request.user,
                    )
                except ValidationError as exc:
                    self.message_user(request, str(exc), level=messages.ERROR)
                    return HttpResponseRedirect(request.get_full_path())
                self.message_user(
                    request,
                    f"Telegram xabar yuborildi: {summary.sent_count}/{summary.recipient_count} ta foydalanuvchi.",
                    level=messages.SUCCESS if summary.failed_count == 0 else messages.WARNING,
                )
                return HttpResponseRedirect(request.get_full_path())
        else:
            form = TelegramAdminMessageForm()

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "accounts": queryset,
            "form": form,
            "action_checkbox_name": ACTION_CHECKBOX_NAME,
            "title": "Send admin message to Telegram users",
        }
        return TemplateResponse(request, "admin/telegram_bot/telegramaccount/send_message.html", context)

    @admin.action(description="Send random verified listing to selected Telegram users")
    def send_random_verified_listing(self, request, queryset):
        try:
            summary = send_random_verified_listing_to_accounts(
                accounts=queryset,
                created_by=request.user,
                request=request,
            )
        except ValidationError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
            return
        except Exception as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
            return
        self.message_user(
            request,
            f"Random verified listing yuborildi: {summary.sent_count}/{summary.recipient_count} ta foydalanuvchi.",
            level=messages.SUCCESS if summary.failed_count == 0 else messages.WARNING,
        )


@admin.register(TelegramAuthSession)
class TelegramAuthSessionAdmin(admin.ModelAdmin):
    list_display = ("purpose", "user", "telegram_account", "created_at", "code_sent_at", "verified_at", "consumed_at")
    search_fields = ("token", "user__email", "telegram_account__username", "telegram_account__telegram_user_id")
    readonly_fields = ("token", "created_at", "updated_at", "code_sent_at", "verified_at", "consumed_at")


@admin.register(TelegramBroadcast)
class TelegramBroadcastAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "kind",
        "listing",
        "is_random_listing",
        "created_by",
        "audience_count",
        "sent_count",
        "failed_count",
        "created_at",
    )
    list_filter = ("kind", "is_random_listing", "created_at")
    search_fields = ("message", "listing__title", "created_by__email")
    autocomplete_fields = ("created_by", "listing")
    readonly_fields = (
        "created_by",
        "kind",
        "listing",
        "message",
        "is_random_listing",
        "audience_count",
        "sent_count",
        "failed_count",
        "created_at",
        "completed_at",
    )

    def has_add_permission(self, request):
        return False


@admin.register(TelegramDeliveryLog)
class TelegramDeliveryLogAdmin(admin.ModelAdmin):
    list_display = ("id", "broadcast", "account", "status", "telegram_message_id", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("broadcast__message", "account__username", "account__user__email", "error_message")
    autocomplete_fields = ("broadcast", "account")
    readonly_fields = ("broadcast", "account", "status", "telegram_message_id", "error_message", "created_at")

    def has_add_permission(self, request):
        return False
