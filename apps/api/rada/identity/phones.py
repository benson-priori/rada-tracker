import re

_STRIP = re.compile(r"[\s\-().]")
_KENYAN = re.compile(r"^\+254[17]\d{8}$", re.ASCII)


def normalise_phone(value: str) -> str:
    raw = _STRIP.sub("", value)
    if raw.startswith("+"):
        digits = raw[1:]
    elif raw.startswith("00"):
        digits = raw[2:]
    elif raw.startswith("0") and len(raw) == 10:
        digits = "254" + raw[1:]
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
