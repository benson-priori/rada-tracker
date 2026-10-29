from datetime import UTC, datetime, timedelta

import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.totp import (
    FakeTotpVerifier,
    Rfc6238Verifier,
    TotpPermanent,
    generate_secret,
    provisioning_uri,
    rfc6238,
    secret_from_base32,
    secret_to_base32,
    select,
    totp_code,
)
from rada.adapters.totp.port import TotpVerifier, hotp, time_step
from rada.core.settings import Settings

RFC_SECRET = b"12345678901234567890"
RFC_VECTORS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


@pytest.mark.parametrize("epoch, eight_digits", RFC_VECTORS)
def test_rfc6238_sha1_test_vectors(epoch, eight_digits):
    at = datetime.fromtimestamp(epoch, tz=UTC)
    assert hotp(RFC_SECRET, epoch // 30, 8) == eight_digits
    assert totp_code(RFC_SECRET, at) == eight_digits[-6:]
    assert Rfc6238Verifier().verify(RFC_SECRET, eight_digits[-6:], at) == epoch // 30


def test_verifier_accepts_one_step_of_drift_each_way_and_returns_the_matched_step():
    v = Rfc6238Verifier()
    secret = generate_secret()
    now = datetime(2026, 10, 16, 12, 0, 15, tzinfo=UTC)
    step = int(now.timestamp()) // 30
    assert v.verify(secret, totp_code(secret, now), now) == step
    assert v.verify(secret, totp_code(secret, now - timedelta(seconds=30)), now) == step - 1
    assert v.verify(secret, totp_code(secret, now + timedelta(seconds=30)), now) == step + 1
    assert v.verify(secret, totp_code(secret, now - timedelta(seconds=60)), now) is None
    assert v.verify(secret, totp_code(secret, now + timedelta(seconds=60)), now) is None


def test_no_drift_verifier_accepts_only_the_current_step():
    v = Rfc6238Verifier(drift=0)
    secret = generate_secret()
    now = datetime(2026, 10, 16, 12, 0, 15, tzinfo=UTC)
    assert v.verify(secret, totp_code(secret, now), now) == int(now.timestamp()) // 30
    assert v.verify(secret, totp_code(secret, now - timedelta(seconds=30)), now) is None


@pytest.mark.parametrize("code", ["", "12345", "1234567", "12345a", "123 456", None, 123456])
def test_malformed_codes_never_verify(code):
    now = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
    assert Rfc6238Verifier().verify(generate_secret(), code, now) is None


def test_wrong_secret_and_empty_secret_never_verify():
    now = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
    secret, other = generate_secret(), generate_secret()
    assert Rfc6238Verifier().verify(other, totp_code(secret, now), now) is None
    assert Rfc6238Verifier().verify(b"", "123456", now) is None


def test_naive_datetimes_are_refused():
    with pytest.raises(TotpPermanent) as e:
        totp_code(generate_secret(), datetime(2026, 10, 16, 12, 0))
    assert e.value.code == "naive_datetime"


def test_secret_helpers_round_trip_and_provisioning_uri_is_well_formed():
    secret = generate_secret()
    assert len(secret) == 20
    assert secret_from_base32(secret_to_base32(secret)) == secret
    assert secret_from_base32("jbsw y3dp ehpk 3pxp") == b"Hello!\xde\xad\xbe\xef"
    uri = provisioning_uri(secret, "ops@priori.co.ke", "Rada")
    assert uri.startswith("otpauth://totp/Rada%3Aops%40priori.co.ke?secret=")
    assert "&digits=6&period=30" in uri and "&algorithm=SHA1" in uri


def test_configuration_mistakes_are_refused():
    with pytest.raises(TotpPermanent):
        generate_secret(8)
    with pytest.raises(TotpPermanent):
        secret_from_base32("not base32 !!!")
    with pytest.raises(ValueError):
        Rfc6238Verifier(digits=7)
    with pytest.raises(ValueError):
        Rfc6238Verifier(period=10)


def test_fake_accepts_only_its_known_code_and_records_attempts():
    now = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
    fake = FakeTotpVerifier(accepted="123456")
    assert fake.verify(b"x", "123456", now) == int(now.timestamp()) // 30
    assert fake.verify(b"x", "654321", now) is None
    assert fake.verify(b"", "123456", now) is None
    assert fake.attempts == ["123456", "654321", "123456"]


def test_select_by_setting_with_rfc6238_as_the_default():
    assert isinstance(select(Settings(_env_file=None)), Rfc6238Verifier)
    assert isinstance(select(Settings(totp_verifier="fake", _env_file=None)), FakeTotpVerifier)
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(totp_verifier="yubikey", _env_file=None))
    assert "fake, rfc6238" in str(e.value)


AT = datetime(2026, 10, 23, 9, 0, 7, tzinfo=UTC)
SECRET = b"0123456789abcdef0123"


class TotpVerifierContract:
    """Every TotpVerifier passes this unchanged; a subclass supplies the verifier and a code it must accept."""

    def verifier(self) -> TotpVerifier:
        raise NotImplementedError

    def valid_code(self, secret: bytes, at: datetime) -> str:
        raise NotImplementedError

    def test_a_valid_code_returns_the_matched_time_step_so_the_caller_can_refuse_replay(self):
        assert self.verifier().verify(SECRET, self.valid_code(SECRET, AT), AT) == time_step(AT)

    @pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef", "12 456", None, 123456])
    def test_malformed_codes_never_verify(self, code):
        assert self.verifier().verify(SECRET, code, AT) is None

    def test_an_empty_secret_never_verifies(self):
        assert self.verifier().verify(b"", self.valid_code(SECRET, AT), AT) is None

    def test_a_naive_datetime_is_refused(self):
        with pytest.raises(TotpPermanent):
            self.verifier().verify(SECRET, self.valid_code(SECRET, AT), AT.replace(tzinfo=None))

    async def test_healthcheck_is_truthful(self):
        v = self.verifier()
        health = await v.healthcheck()
        assert health.ok and health.adapter == v.name


class TestRfc6238Contract(TotpVerifierContract):
    def verifier(self) -> TotpVerifier:
        return Rfc6238Verifier()

    def valid_code(self, secret: bytes, at: datetime) -> str:
        return totp_code(secret, at)


class TestFakeTotpContract(TotpVerifierContract):
    def verifier(self) -> TotpVerifier:
        return FakeTotpVerifier()

    def valid_code(self, secret: bytes, at: datetime) -> str:
        return "123456"


async def test_rfc6238_health_fails_when_hmac_sha1_is_unavailable(monkeypatch):
    monkeypatch.setattr(rfc6238, "self_test", lambda: False)
    health = await Rfc6238Verifier().healthcheck()
    assert not health.ok and health.detail == "rfc6238_self_test_failed"
