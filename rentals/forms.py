from __future__ import annotations

from django import forms
from django.core.exceptions import ValidationError

from telegram_bot.services import complete_signup, validate_signup_session


class NamedSignupForm(forms.Form):
    name = forms.CharField(max_length=150)
    telegram_token = forms.CharField(widget=forms.HiddenInput())
    telegram_code = forms.CharField(max_length=6)

    def clean_telegram_code(self):
        return (self.cleaned_data.get("telegram_code") or "").strip()

    def clean(self):
        cleaned_data = super().clean()
        token = cleaned_data.get("telegram_token")
        code = cleaned_data.get("telegram_code")
        if not token:
            raise ValidationError("Telegram session token missing. Open the bot again.")
        if not code:
            raise ValidationError("Enter the Telegram code from the bot.")
        self.telegram_auth_session = validate_signup_session(token, code)
        return cleaned_data

    def signup(self, request, user):
        user.first_name = (self.cleaned_data.get("name") or "").strip()
        user.save(update_fields=["first_name"])
        complete_signup(request, self.cleaned_data.get("telegram_token", ""), user)
