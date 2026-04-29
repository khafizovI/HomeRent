from __future__ import annotations

import time

from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError

from telegram_bot.client import TelegramClientError, get_updates, send_message
from telegram_bot.services import bot_is_configured, handle_start_command


class Command(BaseCommand):
    help = "Run the Telegram bot in long-polling mode."

    def handle(self, *args, **options):
        if not bot_is_configured():
            raise CommandError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_BOT_USERNAME first.")

        offset = None
        self.stdout.write(self.style.SUCCESS("Telegram bot polling started."))

        while True:  # pragma: no cover
            try:
                updates = get_updates(offset=offset, timeout=25)
                for update in updates:
                    offset = int(update["update_id"]) + 1
                    message = update.get("message") or {}
                    text = (message.get("text") or "").strip()
                    if not text.startswith("/start"):
                        continue
                    chat = message.get("chat") or {}
                    from_user = message.get("from") or {}
                    chat_id = chat.get("id")
                    if not chat_id or not from_user:
                        continue
                    parts = text.split(maxsplit=1)
                    token = parts[1].strip() if len(parts) > 1 else ""
                    try:
                        reply = handle_start_command(chat_id=int(chat_id), from_user=from_user, token=token or None)
                        send_message(
                            int(chat_id),
                            reply.text,
                            parse_mode=reply.parse_mode,
                            reply_markup=reply.reply_markup,
                        )
                    except ValidationError as exc:
                        send_message(int(chat_id), str(exc))
            except TelegramClientError as exc:
                self.stderr.write(str(exc))
                time.sleep(5)
