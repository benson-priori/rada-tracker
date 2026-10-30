"""The browser's address as the web apps' server side signs it. Those apps run on a shared host, so through nginx
every user would arrive with that host's address, which the host's other tenants also use. The API takes the address
the apps send only under an HMAC made with a key both sides hold, and only inside a short window."""

import base64
import hashlib
import hmac
import ipaddress
import re
from collections.abc import Mapping

IP_HEADER = "x-rada-client-ip"
SIG_HEADER = "x-rada-client-sig"
WINDOW_SECONDS = 60
MAX_ADDRESS = 64
_SIG = re.compile(r"v1;k=([a-z0-9-]{1,32});t=([0-9]{1,12});s=([A-Za-z0-9_-]{43})")


class SignatureRefused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def canonical(address: str) -> str:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.scope_id is not None:
            raise ValueError("scoped address")
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
    return str(ip)


def mac(key: bytes, kid: str, t: str, address: str) -> str:
    message = f"rada-client-ip/v1\n{kid}\n{t}\n{address}".encode()
    return base64.urlsafe_b64encode(hmac.new(key, message, hashlib.sha256).digest()).rstrip(b"=").decode()


def signed_address(address: str, signature: str, keys: Mapping[str, bytes], now: float) -> str:
    """The canonical address when `signature` vouches for `address` as sent; otherwise `SignatureRefused` names why."""
    found = _SIG.fullmatch(signature)
    if found is None or len(address) > MAX_ADDRESS:
        raise SignatureRefused("malformed")
    kid, t, presented = found.groups()
    key = keys.get(kid)
    if key is None:
        raise SignatureRefused("unknown_key")
    if abs(now - int(t)) > WINDOW_SECONDS:
        raise SignatureRefused("stale")
    if not hmac.compare_digest(presented, mac(key, kid, t, address)):
        raise SignatureRefused("bad_signature")
    try:
        return canonical(address)
    except ValueError:
        raise SignatureRefused("bad_address") from None
