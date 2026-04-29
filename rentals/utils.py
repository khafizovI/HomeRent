from __future__ import annotations


def display_name_for_user(user) -> str:
    if not user:
        return "Unknown user"

    get_full_name = getattr(user, "get_full_name", None)
    if callable(get_full_name):
        full_name = (get_full_name() or "").strip()
        if full_name:
            return full_name

    first_name = (getattr(user, "first_name", "") or "").strip()
    if first_name:
        return first_name

    username = (getattr(user, "username", "") or "").strip()
    if username:
        return username

    email = (getattr(user, "email", "") or "").strip()
    if email:
        return email.split("@", 1)[0].strip() or email

    pk = getattr(user, "pk", None)
    if pk is not None:
        return f"User #{pk}"
    return "Unknown user"


def display_initial_for_user(user) -> str:
    name = display_name_for_user(user).strip()
    return name[:1].upper() if name else "?"
