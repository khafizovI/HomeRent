from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .services import (
    complete_dashboard_link,
    complete_login,
    complete_password_reset,
    set_flash,
    unlink_dashboard_account,
)


def telegram_login_with_code(request):
    if request.method != "POST":
        return redirect(reverse("account_login"))
    lang = request.POST.get("lang", request.GET.get("lang", "en"))
    token = request.POST.get("telegram_token", "")
    code = request.POST.get("telegram_code", "")
    next_url = request.POST.get("next", "") or reverse("dashboard")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = reverse("dashboard")
    try:
        complete_login(request, token, code)
    except ValidationError as exc:
        set_flash(request, "login", "error", str(exc))
        return redirect(f"{reverse('account_login')}?lang={lang}")
    set_flash(request, "login", "success", "Telegram orqali muvaffaqiyatli kirdingiz.")
    return redirect(next_url)


def telegram_password_reset_with_code(request):
    if request.method != "POST":
        return redirect(reverse("account_reset_password"))
    lang = request.POST.get("lang", request.GET.get("lang", "en"))
    token = request.POST.get("telegram_token", "")
    code = request.POST.get("telegram_code", "")
    password1 = request.POST.get("password1", "")
    password2 = request.POST.get("password2", "")
    try:
        complete_password_reset(request, token, code, password1, password2)
    except ValidationError as exc:
        set_flash(request, "reset", "error", str(exc))
        return redirect(f"{reverse('account_reset_password')}?lang={lang}")
    set_flash(request, "dashboard", "success", "Parol Telegram orqali yangilandi.")
    return redirect(f"{reverse('account_settings')}?lang={lang}&password_changed=1")


@login_required
def telegram_link_dashboard(request):
    if request.method != "POST":
        return redirect(reverse("account_settings"))
    lang = request.POST.get("lang", request.GET.get("lang", "en"))
    token = request.POST.get("telegram_token", "")
    code = request.POST.get("telegram_code", "")
    try:
        complete_dashboard_link(request, request.user, token, code)
    except ValidationError as exc:
        set_flash(request, "dashboard", "error", str(exc))
        return redirect(f"{reverse('account_settings')}?lang={lang}")
    set_flash(request, "dashboard", "success", "Telegram akkauntingiz muvaffaqiyatli ulandi.")
    return redirect(f"{reverse('account_settings')}?lang={lang}")


@login_required
def telegram_unlink_dashboard(request):
    if request.method != "POST":
        return redirect(reverse("account_settings"))
    lang = request.POST.get("lang", request.GET.get("lang", "en"))
    if unlink_dashboard_account(request.user):
        set_flash(request, "dashboard", "success", "Telegram akkaunt bog'lanishi olib tashlandi.")
    else:
        set_flash(request, "dashboard", "error", "Bog'langan Telegram akkaunt topilmadi.")
    return redirect(f"{reverse('account_settings')}?lang={lang}")
