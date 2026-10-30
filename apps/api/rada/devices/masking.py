import re

_SECRET = re.compile(r"(?<![0-9])(3003|3004|802)(:|\s+Value:)[^;\s]+")


def mask_secrets(text: str) -> str:
    """db's `devices.mask_secrets` for log lines: the values of 3003 (SMS login), 3004 (SMS password) and 802
    (Bluetooth PIN) read as ***. The text sent to the tracker and the text stored stay as written."""
    return _SECRET.sub(r"\1\2***", text)
