"""Labels for Cursor account slots (live login vs saved token file)."""

from __future__ import annotations

from cursor_auth import (
    AuthError,
    get_access_token,
    jwt_email_claim,
    jwt_subject_claim,
    read_access_token_from_file,
)


def short_email_display(email: str) -> str:
    """Compact label: jonderecknifas@gmail.com → jonderecknifas@gmail."""
    text = (email or "").strip()
    lower = text.lower()
    if lower.endswith("@gmail.com"):
        return text[: -len(".com")]
    return text


def same_account_email(first: str | None, second: str | None) -> bool:
    """True when both emails are present and refer to the same account.

    Used by the pill and expanded card to avoid showing Grok Build and Grok
    (grok.com) twice when they are signed into the same email.
    """
    a = (first or "").strip().lower()
    b = (second or "").strip().lower()
    return bool(a and b and "@" in a and "@" in b and a == b)


def same_cursor_account(
    token_a: str | None,
    token_b: str | None,
    *,
    email_a: str | None = None,
    email_b: str | None = None,
) -> bool:
    """True when two Cursor tokens/logins belong to the same user account."""
    sub_a = jwt_subject_claim(token_a) if token_a else None
    sub_b = jwt_subject_claim(token_b) if token_b else None
    if sub_a and sub_b:
        return sub_a == sub_b
    ea = email_a or (jwt_email_claim(token_a) if token_a else None)
    eb = email_b or (jwt_email_claim(token_b) if token_b else None)
    return same_account_email(ea, eb)


def format_cursor_account_title(
    email: str | None, *, prefix: str = "Grok Build"
) -> str:
    if not email or "@" not in email:
        return "Grok Build" if prefix == "Grok Build" else f"{prefix} Models"
    return f"{prefix} ({short_email_display(email)})"


def cursor_slot_label(
    *,
    prefix: str,
    token: str | None,
    override: str = "",
    auto_from_email: bool = True,
    fallback: str,
) -> str:
    custom = (override or "").strip()
    if custom:
        return custom
    if auto_from_email and token:
        email = jwt_email_claim(token)
        if email:
            return format_cursor_account_title(email, prefix=prefix)
    return fallback


def resolve_live_cursor_token() -> str:
    return get_access_token()


def resolve_file_cursor_token(path: str) -> str:
    if not (path or "").strip():
        raise AuthError("Secondary Cursor token file is not set.")
    return read_access_token_from_file(path)
