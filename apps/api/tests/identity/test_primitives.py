"""Token, code, TOTP, secret box and password primitives. Enforces REVIEW R6.3 (secrets hashed before storage,
constant-time comparison) and ADR-0016/0017 parameters."""

import base64
from datetime import UTC, datetime, timedelta

import pytest

from rada.adapters.totp import Rfc6238Verifier, port as totp
from rada.adapters.totp.port import TotpPermanent
from rada.identity import passwords, tokens
from rada.identity.secretbox import SecretBox

NOW = datetime(2026, 10, 16, 9, 0, 0, tzinfo=UTC)


def test_tokens_have_kind_prefix_and_256_bits():
    t = tokens.new_token("at")
    assert t.startswith("rada_at_") and tokens.token_kind(t) == "at"
    assert len(t) == len("rada_at_") + 43
    assert tokens.token_kind("rada_xx_" + "a" * 43) is None
    assert tokens.token_kind("rada_at_short") is None
    assert tokens.new_token("rt") != tokens.new_token("rt")
    with pytest.raises(ValueError):
        tokens.new_token("su")


def test_token_hash_is_sha256_hex_and_codes_are_peppered():
    t = tokens.new_token("rt")
    assert len(tokens.token_hash(t)) == 64 and tokens.token_hash(t) == tokens.token_hash(t)
    code = tokens.new_code()
    assert len(code) == 6 and code.isdigit()
    h1 = tokens.code_hash("123456", "+254712345678", b"pepper-a")
    h2 = tokens.code_hash("123456", "+254712345678", b"pepper-b")
    h3 = tokens.code_hash("123456", "+254799999999", b"pepper-a")
    assert len({h1, h2, h3}) == 3
    assert tokens.key_hash("+254712345678") != "+254712345678"
    assert tokens.equal("abc", "abc") and not tokens.equal("abc", "abd")


def test_totp_known_vector_rfc6238_sha1():
    secret = b"12345678901234567890"
    at = datetime.fromtimestamp(59, tz=UTC)
    assert totp.totp_code(secret, at, digits=8) == "94287082"
    assert totp.totp_code(secret, datetime.fromtimestamp(1111111109, tz=UTC), digits=8) == "07081804"


def test_totp_verifier_window_and_counter():
    """Runs against rada.adapters.totp, which replaced the identity copy on 2026-10-17 after the adapters
    session showed the two agreed on 2000 code pairs and 14000 verify calls. The counter return is what
    identity.staff uses for replay rejection, so it is asserted here rather than assumed."""
    secret = totp.generate_secret()
    assert len(secret) == 20
    v = Rfc6238Verifier()
    code_now = totp.totp_code(secret, NOW)
    counter = v.verify(secret, code_now, NOW)
    assert counter == totp.time_step(NOW)
    assert v.verify(secret, totp.totp_code(secret, NOW - timedelta(seconds=30)), NOW) == counter - 1
    assert v.verify(secret, totp.totp_code(secret, NOW + timedelta(seconds=30)), NOW) == counter + 1
    assert v.verify(secret, totp.totp_code(secret, NOW + timedelta(seconds=90)), NOW) is None
    assert v.verify(secret, "12345", NOW) is None and v.verify(secret, "12345a", NOW) is None
    with pytest.raises(TotpPermanent):
        totp.time_step(datetime(2026, 1, 1))


def test_provisioning_uri_has_no_padding_and_escapes_label():
    uri = totp.provisioning_uri(b"\x00" * 20, "ops@example.test", "Rada")
    assert uri.startswith(
        "otpauth://totp/Rada%3Aops%40example.test?secret=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&issuer=Rada"
    )
    assert "=" not in uri.split("secret=")[1].split("&")[0]


def test_secretbox_roundtrip_versioned_and_bound_to_aad():
    key = b"k" * 32
    box = SecretBox(key)
    blob = box.encrypt(b"totp-secret", b"user-1")
    assert blob[:1] == b"\x01" and len(blob) == 1 + 12 + len(b"totp-secret") + 16
    assert box.decrypt(blob, b"user-1") == b"totp-secret"
    with pytest.raises(ValueError):
        box.decrypt(blob, b"user-2")
    with pytest.raises(ValueError):
        box.decrypt(b"\x02" + blob[1:], b"user-1")
    with pytest.raises(ValueError):
        SecretBox(b"short")
    assert box.encrypt(b"x", b"a") != box.encrypt(b"x", b"a")


def test_secretbox_from_setting_accepts_base64_and_hex():
    key = bytes(range(32))
    for encoded in (base64.urlsafe_b64encode(key).decode(), base64.b64encode(key).decode(), key.hex()):
        assert SecretBox.from_setting(encoded).decrypt(SecretBox(key).encrypt(b"v", b"a"), b"a") == b"v"
    with pytest.raises(ValueError):
        SecretBox.from_setting("not-a-key")


def test_argon2_parameters_pinned_by_adr_0017():
    h = passwords.hash_password("a strong enough passphrase")
    assert h.startswith("$argon2id$v=19$m=65536,t=3,p=1$")
    ok, rehash = passwords.verify_password(h, "a strong enough passphrase")
    assert ok and not rehash
    assert passwords.verify_password(h, "a strong enough passphrasE") == (False, False)
    assert passwords.verify_password("not-a-hash", "x") == (False, False)


def test_password_policy():
    assert passwords.policy_error("short", None) == "password_too_short"
    assert passwords.policy_error("x" * 129, None) == "password_too_long"
    assert passwords.policy_error("mercy.akinyi-rocks-2026", "mercy.akinyi@rada.example") == "password_contains_email"
    assert passwords.policy_error("a fine long passphrase", "mercy@rada.example") is None
    assert passwords.normalise("Å") == "Å"


async def test_unknown_account_still_pays_for_a_verify():
    ok, rehash = await passwords.verify_password_async(None, "whatever it is")
    assert (ok, rehash) == (False, False)
    h = await passwords.hash_password_async("another fine passphrase")
    assert (await passwords.verify_password_async(h, "another fine passphrase"))[0]
