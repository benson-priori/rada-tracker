from typing import TYPE_CHECKING

from rada.adapters.registry import Registry
from rada.adapters.totp.fake import FakeTotpVerifier
from rada.adapters.totp.port import (
    TotpError,
    TotpPermanent,
    TotpVerifier,
    generate_secret,
    provisioning_uri,
    secret_from_base32,
    secret_to_base32,
    totp_code,
)
from rada.adapters.totp.rfc6238 import Rfc6238Verifier

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "FakeTotpVerifier",
    "Rfc6238Verifier",
    "TotpError",
    "TotpPermanent",
    "TotpVerifier",
    "generate_secret",
    "provisioning_uri",
    "registry",
    "secret_from_base32",
    "secret_to_base32",
    "select",
    "totp_code",
]

registry: Registry[TotpVerifier] = Registry("totp", "RADA_TOTP_VERIFIER")
registry.add("rfc6238", lambda settings: Rfc6238Verifier())
registry.add("fake", lambda settings: FakeTotpVerifier())


def select(settings: "Settings") -> TotpVerifier:
    return registry.build(settings.totp_verifier, settings)
