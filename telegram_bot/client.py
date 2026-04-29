from __future__ import annotations

import mimetypes
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings


class TelegramClientError(RuntimeError):
    pass


def _require_bot_token() -> str:
    token = (getattr(settings, "TELEGRAM_BOT_TOKEN", "") or "").strip()
    if not token:
        raise TelegramClientError("TELEGRAM_BOT_TOKEN is not configured.")
    return token


def _request_json(method: str, payload: dict[str, object] | None = None, timeout: int = 30):
    token = _require_bot_token()
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload or {}).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:  # pragma: no cover
        raise TelegramClientError(str(exc)) from exc
    if not body.get("ok"):
        raise TelegramClientError(str(body))
    return body.get("result")


def _request_multipart(
    method: str,
    fields: dict[str, object] | None = None,
    files: list[tuple[str, str, bytes, str]] | None = None,
    timeout: int = 30,
):
    token = _require_bot_token()
    url = f"https://api.telegram.org/bot{token}/{method}"
    boundary = "----HomeRentTelegramBoundary7MA4YWxkTrZu0gW"
    body = bytearray()

    for name, value in (fields or {}).items():
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        body.extend(str(value).encode("utf-8"))
        body.extend(b"\r\n")

    for field_name, filename, content, content_type in files or []:
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8")
        )
        body.extend(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
        body.extend(content)
        body.extend(b"\r\n")

    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    request = Request(
        url,
        data=bytes(body),
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:  # pragma: no cover
        raise TelegramClientError(str(exc)) from exc
    if not body.get("ok"):
        raise TelegramClientError(str(body))
    return body.get("result")


def send_message(
    chat_id: int,
    text: str,
    *,
    parse_mode: str | None = None,
    reply_markup: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": text,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    result = _request_json("sendMessage", payload)
    return result if isinstance(result, dict) else {}


def send_photo(
    chat_id: int,
    *,
    photo: str | bytes,
    caption: str = "",
    parse_mode: str | None = None,
    reply_markup: dict[str, object] | None = None,
    filename: str = "listing.jpg",
    content_type: str | None = None,
) -> dict[str, object]:
    if isinstance(photo, str):
        payload: dict[str, object] = {
            "chat_id": chat_id,
            "photo": photo,
        }
        if caption:
            payload["caption"] = caption
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = reply_markup
        result = _request_json("sendPhoto", payload)
        return result if isinstance(result, dict) else {}

    guessed_type = content_type or mimetypes.guess_type(filename)[0] or "image/jpeg"
    fields: dict[str, object] = {"chat_id": chat_id}
    if caption:
        fields["caption"] = caption
    if parse_mode:
        fields["parse_mode"] = parse_mode
    if reply_markup:
        fields["reply_markup"] = json.dumps(reply_markup)
    safe_filename = Path(filename or "listing.jpg").name
    result = _request_multipart(
        "sendPhoto",
        fields=fields,
        files=[("photo", safe_filename, photo, guessed_type)],
    )
    return result if isinstance(result, dict) else {}


def get_updates(offset: int | None = None, timeout: int = 25) -> list[dict[str, object]]:
    payload: dict[str, object] = {"timeout": timeout}
    if offset is not None:
        payload["offset"] = offset
    result = _request_json("getUpdates", payload=payload, timeout=timeout + 5)
    return result if isinstance(result, list) else []
