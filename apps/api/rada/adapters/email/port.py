"""Email delivery port, error taxonomy, validation and safe OTP email templates.

Never log raw email addresses or verification codes: use `recipient_hash` for structured logs.
"""

import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, Protocol

from rada.adapters.errors import AdapterError, HealthResult, Indeterminate, Permanent, Temporary
from rada.adapters.http import ErrorFamily
from rada.adapters.validation import IDEMPOTENCY_KEY_RULE, idempotency_key_ok

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,24}$")

OtpPurpose = Literal["sign_in", "staff_sign_in", "step_up"]

_PURPOSE_COPY: dict[OtpPurpose, tuple[str, str, str]] = {
    "sign_in": (
        "Rada — Your sign-in code",
        "Verify it's you",
        "Use the code below to sign in to your Rada account.",
    ),
    "staff_sign_in": (
        "Rada Office — Your sign-in code",
        "Verify your staff sign-in",
        "Use the code below to complete your sign-in to Rada Office.",
    ),
    "step_up": (
        "Rada — Security verification code",
        "Confirm this action",
        "Use the code below to confirm your security check in Rada.",
    ),
}


class EmailError(AdapterError):
    code = "email_error"


class EmailTemporary(EmailError, Temporary):
    code = "email_temporary"


class EmailPermanent(EmailError, Permanent):
    code = "email_permanent"


class EmailServiceRefused(EmailError, Permanent):
    """The provider refused Rada itself (its key, its sender or its account), so no address would have worked."""

    code = "email_service_refused"


class EmailIndeterminate(EmailError, Indeterminate):
    code = "email_indeterminate"


ERRORS = ErrorFamily(EmailTemporary, EmailPermanent, EmailIndeterminate)


@dataclass(frozen=True)
class EmailResult:
    provider_id: str
    accepted: bool = True


class EmailGateway(Protocol):
    name: str

    async def send(
        self,
        to_email: str,
        subject: str,
        body_text: str,
        body_html: str,
        idempotency_key: str,
    ) -> EmailResult: ...

    async def healthcheck(self) -> HealthResult: ...

    async def aclose(self) -> None: ...


def escape_html(value: str) -> str:
    return html.escape(value, quote=True)


def one_line(value: str) -> str:
    """Fold control and format characters (CR, LF, NUL, bidi overrides) into spaces so headers cannot be injected."""
    return " ".join("".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in value).split())


def recipient_hash(address: str) -> str:
    return hashlib.sha256(address.strip().lower().encode("utf-8")).hexdigest()[:12]


def validate_email(raw: str) -> str:
    value = (raw or "").strip().lower()
    if not value or len(value) > 254 or not _EMAIL.fullmatch(value):
        raise EmailPermanent("invalid_email", "destination must be a valid email address")
    return value


def validate_subject(raw: str) -> str:
    cleaned = one_line(raw or "")
    if not cleaned:
        raise EmailPermanent("empty_subject", "email subject is empty")
    if len(cleaned) > 200:
        raise EmailPermanent("subject_too_long", "email subject must be at most 200 characters")
    return cleaned


def validate_body(raw: str, label: str = "body") -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise EmailPermanent(f"empty_{label}", f"email {label} is empty")
    return raw


def validate_idempotency_key(key: str) -> str:
    if not idempotency_key_ok(key):
        raise EmailPermanent("invalid_idempotency_key", IDEMPOTENCY_KEY_RULE)
    return key


def render_otp_email(code: str, *, purpose: OtpPurpose = "sign_in", ttl_minutes: int = 10) -> tuple[str, str, str]:
    """Return `(subject, body_text, body_html)` for a 6-digit verification code.

    Inline styles only, no remote images, no scripts, and every interpolated value is HTML-escaped.
    """
    subject, heading, intro = _PURPOSE_COPY[purpose]
    safe_code = one_line(code)
    body_text = (
        f"{heading}\n\n"
        f"{intro}\n\n"
        f"Your Rada code: {safe_code}\n\n"
        f"This code expires in {ttl_minutes} minutes. Never share this code with anyone.\n"
        "If you did not request this, you can safely ignore this email."
    )
    digits = "".join(
        '<span style="display:inline-block;width:40px;height:48px;'
        "line-height:48px;text-align:center;font-size:24px;font-weight:700;"
        "border:1px solid #E5E7EB;border-radius:8px;margin:0 4px;"
        f'background:#FFFFFF;color:#0F172A;">{escape_html(ch)}</span>'
        for ch in safe_code
    )
    body_html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape_html(subject)}</title></head>"
        '<body style="margin:0;padding:0;background:#F4F5F7;color:#0F172A;'
        'font-family:Inter,Arial,Helvetica,sans-serif;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F5F7;">'
        '<tr><td align="center" style="padding:24px 12px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:480px;background:#FFFFFF;border:1px solid #E5E7EB;border-radius:10px;">'
        '<tr><td style="padding:20px 28px;border-bottom:3px solid #0F172A;">'
        '<span style="font-size:20px;font-weight:800;letter-spacing:1px;color:#0F172A;">rada</span>'
        "</td></tr>"
        '<tr><td style="padding:28px;">'
        f'<h2 style="margin:0 0 8px;font-size:22px;color:#0F172A;">{escape_html(heading)}</h2>'
        f'<p style="margin:0 0 24px;font-size:14px;line-height:1.5;color:#475569;">{escape_html(intro)}</p>'
        f'<div style="text-align:center;margin:24px 0;">{digits}</div>'
        f'<p style="margin:24px 0 0;font-size:13px;line-height:1.5;color:#64748B;">'
        f"This code expires in {ttl_minutes} minutes. Never share a sign-in code. "
        "If you did not request this, you can safely ignore this email.</p>"
        "</td></tr>"
        '<tr><td style="padding:16px 28px;border-top:1px solid #E5E7EB;font-size:12px;color:#94A3B8;'
        'text-align:center;">This is an automatic message from Rada.</td></tr>'
        "</table></td></tr></table></body></html>"
    )
    return subject, body_text, body_html


def render_password_link_email(link: str, *, name: str | None, ttl_hours: int) -> tuple[str, str, str]:
    """Return `(subject, body_text, body_html)` for a staff user's first-password link.

    The link is the platform's own address with the token in its fragment, never outside text. Inline styles only, no
    remote images, no scripts, and every interpolated value is HTML-escaped.
    """
    subject = "Set your Rada Office password"
    greeting = f"Hello {one_line(name)}," if name and one_line(name) else "Hello,"
    intro = "Set your Rada Office password"
    warning = f"Works once, expires in {ttl_hours} hours. Don't forward it."
    body_text = "\n\n".join((greeting, f"{intro}: {link}", warning)) + "\n"
    safe_link = escape_html(link)
    body_html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        f"<title>{escape_html(subject)}</title></head>"
        '<body style="margin:0;padding:0;background:#F4F5F7;color:#0F172A;'
        'font-family:Inter,Arial,Helvetica,sans-serif;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F5F7;">'
        '<tr><td align="center" style="padding:24px 12px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:480px;background:#FFFFFF;border:1px solid #E5E7EB;border-radius:10px;">'
        '<tr><td style="padding:20px 28px;border-bottom:3px solid #0F172A;">'
        '<span style="font-size:20px;font-weight:800;letter-spacing:1px;color:#0F172A;">rada</span>'
        "</td></tr>"
        '<tr><td style="padding:28px;">'
        f'<p style="margin:0 0 8px;font-size:16px;color:#0F172A;">{escape_html(greeting)}</p>'
        f'<p style="margin:0 0 24px;font-size:14px;line-height:1.5;color:#475569;">{escape_html(intro)}.</p>'
        '<div style="text-align:center;margin:24px 0;">'
        f'<a href="{safe_link}" rel="noreferrer" style="display:inline-block;padding:12px 24px;border-radius:8px;'
        'background:#0F172A;color:#FFFFFF;font-size:15px;font-weight:700;text-decoration:none;">'
        "Set password</a></div>"
        f'<p style="margin:24px 0 0;font-size:13px;line-height:1.5;color:#64748B;">{escape_html(warning)}</p>'
        "</td></tr>"
        '<tr><td style="padding:16px 28px;border-top:1px solid #E5E7EB;font-size:12px;color:#94A3B8;'
        'text-align:center;">This is an automatic message from Rada.</td></tr>'
        "</table></td></tr></table></body></html>"
    )
    return subject, body_text, body_html


_APP_NAMES = {"owner": "the Rada owner app", "fundi": "the Rada Fundi app"}


def render_no_app_access_email(app: str, *, office_url: str | None) -> tuple[str, str, str]:
    """Return `(subject, body_text, body_html)` for a sign-in code asked for at an app this address cannot use.

    Sent in place of the code, so the person learns why at once instead of after typing a code that cannot work, and
    the answer on screen stays the same as for any address. It carries no code and no link that signs anyone in;
    `office_url` is the platform's own office address, shown for staff. Inline styles only, every interpolated value
    HTML-escaped.
    """
    app_name = _APP_NAMES[app]
    subject = "Rada — No sign-in code sent"
    heading = "No code was sent"
    lines = [
        f"Someone asked to sign in to {app_name} with this email address. This address does not have access to it, "
        "so no code was sent.",
        "If you need access, ask whoever runs your Rada account, or Rada support, to add it.",
    ]
    if office_url:
        lines.append(f"Rada staff sign in to the office at {office_url}.")
    footer = "If you did not ask to sign in, you can ignore this email. Nothing has changed on your account."
    body_text = "\n\n".join((heading, *lines, footer)) + "\n"
    paragraphs = "".join(
        f'<p style="margin:0 0 16px;font-size:14px;line-height:1.5;color:#475569;">{escape_html(line)}</p>'
        for line in lines
    )
    body_html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape_html(subject)}</title></head>"
        '<body style="margin:0;padding:0;background:#F4F5F7;color:#0F172A;'
        'font-family:Inter,Arial,Helvetica,sans-serif;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F5F7;">'
        '<tr><td align="center" style="padding:24px 12px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:480px;background:#FFFFFF;border:1px solid #E5E7EB;border-radius:10px;">'
        '<tr><td style="padding:20px 28px;border-bottom:3px solid #0F172A;">'
        '<span style="font-size:20px;font-weight:800;letter-spacing:1px;color:#0F172A;">rada</span>'
        "</td></tr>"
        '<tr><td style="padding:28px;">'
        f'<h2 style="margin:0 0 16px;font-size:22px;color:#0F172A;">{escape_html(heading)}</h2>'
        f"{paragraphs}"
        f'<p style="margin:24px 0 0;font-size:13px;line-height:1.5;color:#64748B;">{escape_html(footer)}</p>'
        "</td></tr>"
        '<tr><td style="padding:16px 28px;border-top:1px solid #E5E7EB;font-size:12px;color:#94A3B8;'
        'text-align:center;">This is an automatic message from Rada.</td></tr>'
        "</table></td></tr></table></body></html>"
    )
    return subject, body_text, body_html
