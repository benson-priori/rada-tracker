import re

# Spelled out, not `\s`: Python's and JavaScript's `\s` differ, and auth.ts uses this same list.
_STRIP = re.compile(r"[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff\-().]")
_KENYAN = re.compile(r"^\+254[17]\d{8}$", re.ASCII)


def normalise_phone(value: str) -> str:
    raw = _STRIP.sub("", value)
    if raw.startswith("+"):
        digits = raw[1:]
    elif raw.startswith("00"):
        digits = raw[2:]
    elif raw.startswith("0") and len(raw) == 10:
        digits = "254" + raw[1:]
    elif raw[:1] in ("7", "1") and len(raw) == 9:
        digits = "254" + raw
    else:
        digits = raw
    if not (digits.isascii() and digits.isdigit()):
        raise ValueError("phone_invalid")
    phone = "+" + digits
    if not _KENYAN.match(phone):
        raise ValueError("phone_invalid")
    return phone


def phone_last3(phone: str) -> str:
    return phone[-3:]
