import asyncio
import io
import json
import logging

import pytest

from rada.core.settings import Settings
from rada.ops import observability as o

IMEI = "354002395635202"


@pytest.fixture
def quiet_env(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.delenv("RADA_SENTRY_DSN", raising=False)
    yield
    o.configure("teardown", s=Settings(sentry_dsn=None, release="x"), stream=io.StringIO())
    logging.getLogger().handlers.clear()


def _settings(**over) -> Settings:
    base = {"sentry_dsn": None, "release": "abc123", "log_format": "json", "log_level": "INFO", "environment": "test"}
    base.update(over)
    return Settings(**base)


def _lines(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


def test_json_line_carries_base_fields_and_extras(quiet_env):
    stream = io.StringIO()
    obs = o.configure("listener", s=_settings(), stream=stream)
    logging.getLogger("rada.test").info("ACK %d records", 3, extra={"imei": IMEI, "records": 3})
    (line,) = _lines(stream)
    assert obs.release == "abc123" and obs.sentry_enabled is False
    assert line["ts"].endswith("Z") and line["level"] == "info" and line["logger"] == "rada.test"
    assert line["msg"] == "ACK 3 records" and line["process"] == "listener" and line["release"] == "abc123"
    assert line["imei"] == IMEI and line["records"] == 3 and isinstance(line["pid"], int)


def test_exception_is_attached_and_base_fields_win_over_extras(quiet_env):
    stream = io.StringIO()
    o.configure("api", s=_settings(), stream=stream)
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("rada.test").exception(
            "failed", extra={"release": "spoofed", "level": "spoofed", "ts": "spoofed"}
        )
    (line,) = _lines(stream)
    assert "ValueError: boom" in line["exc"]
    assert (
        line["process"] == "api"
        and line["level"] == "error"
        and line["release"] == "abc123"
        and line["ts"].endswith("Z")
    )


async def test_bind_is_task_local_and_nests(quiet_env):
    stream = io.StringIO()
    o.configure("worker", s=_settings(), stream=stream)
    log = logging.getLogger("rada.test")

    async def one():
        with o.bind(imei="1" * 15):
            await asyncio.sleep(0.01)
            with o.bind(tenant_id="t1"):
                log.info("inner")
            log.info("outer")

    async def two():
        with o.bind(imei="2" * 15):
            await asyncio.sleep(0)
            log.info("other task")

    await asyncio.gather(one(), two())
    log.info("no context")
    by_msg = {line["msg"]: line for line in _lines(stream)}
    assert by_msg["inner"]["imei"] == "1" * 15 and by_msg["inner"]["tenant_id"] == "t1"
    assert by_msg["outer"]["imei"] == "1" * 15 and "tenant_id" not in by_msg["outer"]
    assert by_msg["other task"]["imei"] == "2" * 15
    assert "imei" not in by_msg["no context"]


def test_text_format_appends_fields(quiet_env):
    stream = io.StringIO()
    o.configure("dev", s=_settings(log_format="text"), stream=stream)
    with o.bind(job="nightly"):
        logging.getLogger("rada.test").warning("slow", extra={"seconds": 1.5})
    out = stream.getvalue()
    assert "WARNING rada.test slow" in out and "job=nightly" in out and "seconds=1.5" in out


@pytest.mark.parametrize(
    "text,expect_hashed",
    [
        (f"tracker {IMEI} connected", True),
        ("call +254712345678 now", True),
        ("call 254712345678 now", True),
        ("call 0712345678 now", True),
        ("call 0112345678 now", True),
        ("TransID QAB1C2D3E4 amount 150000", False),
        ("sixteen 1234567890123456 digits", False),
        ("date 2026-10-16 plate KDA 482Q", False),
    ],
)
def test_scrub_text_targets_only_imeis_and_kenyan_phones(text, expect_hashed):
    out = o.scrub_text(text)
    if expect_hashed:
        assert "imei:" in out or "phone:" in out
        assert IMEI not in out and "712345678" not in out and "112345678" not in out
    else:
        assert out == text


def test_phone_formats_hash_identically_and_keys_change_the_hash():
    a = o.scrub_text("+254712345678")
    b = o.scrub_text("0712345678")
    c = o.scrub_text("254712345678")
    assert a == b == c and a.startswith("phone:") and len(a) == len("phone:") + 12
    assert o.scrub_text("0712345678", key=b"k1") != a
    assert o.pii_hash(IMEI) != o.pii_hash(IMEI, key=b"k1")


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "GET https://maps.googleapis.com/maps/api/geocode/json?latlng=-1.2,36.8&key=AIzaSyFAKE failed",
            "GET https://maps.googleapis.com/maps/api/geocode/json?latlng=-1.2,36.8&key=REDACTED failed",
        ),
        ("https://a/b?access_token=abc.def", "https://a/b?access_token=REDACTED"),
        ("https://a/b?signature=zzz&Key=YYY&other=keep", "https://a/b?signature=REDACTED&Key=REDACTED&other=keep"),
        ("https://a/b?client_secret=s&x=1", "https://a/b?client_secret=REDACTED&x=1"),
        ("https://hc-ping.com/pingkey123/nightly-backup", "https://hc-ping.com/REDACTED/nightly-backup"),
        ("no url here, key=value in prose", "no url here, key=value in prose"),
        ("https://a/b?latlng=-1.2,36.8", "https://a/b?latlng=-1.2,36.8"),
    ],
)
def test_credentials_carried_in_a_url_are_redacted(text, expected):
    """Defence in depth: an adapter should not let a credential-bearing URL reach an exception message, and
    that is fixed in the adapter. This keeps the next provider that needs one from inheriting the exposure.
    The healthchecks ping key is a path segment, not a query parameter, so it needs its own rule."""
    assert o.scrub_text(text) == expected


def test_a_redacted_url_survives_nesting_and_the_sentry_path():
    event = {"message": "geocode failed", "extra": {"url": "https://x/y?api_key=AIzaSyFAKE&imei=" + IMEI}}
    out = o.scrub(event)
    assert "AIzaSyFAKE" not in json.dumps(out)
    assert "api_key=REDACTED" in out["extra"]["url"] and IMEI not in out["extra"]["url"]


def test_scrub_walks_nested_structures():
    event = {
        "message": f"imei {IMEI}",
        "extra": {"phones": ["0712345678", "+254712345678"], "nested": {"imei": IMEI, "count": 3}},
        "breadcrumbs": [{"message": "tracker " + IMEI, "data": ("0712345678",)}],
    }
    out = o.scrub(event)
    dumped = json.dumps(out)
    assert IMEI not in dumped and "712345678" not in dumped
    assert out["extra"]["nested"]["count"] == 3
    assert isinstance(out["breadcrumbs"][0]["data"], tuple)


def test_sentry_events_are_scrubbed_through_the_real_sdk(quiet_env):
    import sentry_sdk
    from sentry_sdk.transport import Transport

    captured = []

    class Recording(Transport):
        def capture_envelope(self, envelope):
            captured.append(envelope)

        def flush(self, timeout, callback=None):
            return None

        def kill(self):
            return None

    stream = io.StringIO()
    obs = o.configure(
        "api",
        s=_settings(sentry_dsn="https://abc@o1.ingest.sentry.io/1", pii_hash_key="pepper"),
        stream=stream,
        sentry_transport=Recording(),
    )
    assert obs.sentry_enabled is True
    logging.getLogger("rada.test").error(f"tracker {IMEI} owner 0712345678 failed", extra={"imei": IMEI})
    sentry_sdk.flush()
    events = [env.get_event() for env in captured if env.get_event() is not None]
    assert events, "the ERROR log line must become a Sentry event"
    dumped = json.dumps(events[0])
    assert IMEI not in dumped and "712345678" not in dumped
    assert "imei:" in dumped and "phone:" in dumped
    assert events[0]["release"] == "abc123" and events[0]["environment"] == "test"
    assert events[0]["tags"]["process"] == "api"


def test_release_resolution_order(tmp_path, monkeypatch):
    assert o.release_sha(Settings(release="pinned")) == "pinned"
    monkeypatch.setattr(o, "ROOT", tmp_path)
    assert o.release_sha(Settings(release=None)) == "dev"
    (tmp_path / "RELEASE").write_text("deadbeef\n", encoding="utf-8")
    assert o.release_sha(Settings(release=None)) == "deadbeef"
