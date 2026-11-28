MASK = "***"
"""Three characters whatever is behind them, so the mask never gives away how long the hidden part is."""


def mask_email(address: str) -> str:
    """An email address as it may be shown back to the person it belongs to: the first character or two of the local
    part, a mask of fixed width, then the domain in full.

    Only leading characters show. A trailing one would give away the numeric suffixes and `+tags` that tell two
    addresses at one provider apart, and a star for each hidden character would give away the length of the local
    part, which is enough to match the account against a breach dump or to guess a company's address format. The
    domain stays whole because the reader is signed in and only has to recognise which of their own addresses this
    is; a screen shown before sign-in would have to hide the domain too, and must not use this.
    """
    local, at, domain = address.rpartition("@")
    if not at or not local or not domain:
        return MASK
    return f"{local[: _revealed(len(local))]}{MASK}@{domain}"


def _revealed(length: int) -> int:
    """One character from two long, two from five, and never more than two: a single letter of a short local part
    already narrows it down far enough."""
    if length < 2:
        return 0
    return 1 if length < 5 else 2
