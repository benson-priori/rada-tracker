"""Sandbox credentials for re-recording cassettes, read from the git-ignored form `.local/sandbox.env`.

A recording is written beside the hand-written cassettes as `sandbox_<scenario>.json`, never over them, and only
after it is checked to carry none of the credentials.
"""

import contextlib
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest
from dotenv import dotenv_values

from rada.adapters.errors import AdapterError
from tests.adapters.replay import RecordingTransport, ReplayTransport

SANDBOX_ENV = Path(__file__).resolve().parents[4] / ".local" / "sandbox.env"
RECORD = os.environ.get("RADA_RECORD_CASSETTES") == "1"
RECORD_REASON = f"fill in {SANDBOX_ENV} and set RADA_RECORD_CASSETTES=1 to re-record from the provider sandbox"


def sandbox(*names: str) -> dict[str, str]:
    """The named values, from the environment first and then the form; skips the test when any is blank."""
    form = {k: v for k, v in dotenv_values(SANDBOX_ENV).items() if v} if SANDBOX_ENV.is_file() else {}
    values = {name: (os.environ.get(name) or form.get(name) or "").strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        pytest.skip(f"fill in {', '.join(missing)} in {SANDBOX_ENV}")
    return values


def save_recording(transport: RecordingTransport, path: Path, secrets: Iterable[str | None]) -> None:
    """Writes the recording only when it carries none of `secrets`.

    `pytest.fail` without a traceback, because a plain assert would have pytest print the secret it compared.
    """
    text = transport.dumps(source="sandbox")
    if any(secret and secret in text for secret in secrets):
        pytest.fail(f"the recording for {path.name} carries a credential and was not written", pytrace=False)
    path.write_bytes(text.encode("utf-8"))


@contextlib.contextmanager
def provider_answer(scenario: str) -> Iterator[None]:
    """Shows a provider refusal as its stable code and detail, which never carry a credential."""
    try:
        yield
    except AdapterError as e:
        pytest.fail(f"{scenario}: {type(e).__name__}({e.code}) {e.detail}", pytrace=False)


def recorded(cassettes: Path) -> dict[str, Path]:
    """The sandbox recordings present, by scenario; skips when none has been recorded yet."""
    found = {p.stem.removeprefix("sandbox_"): p for p in sorted(cassettes.glob("sandbox_*.json"))}
    if not found:
        pytest.skip(f"no sandbox recording yet: {RECORD_REASON}")
    return found


def replay(path: Path) -> ReplayTransport:
    t = ReplayTransport()
    t.load(path)
    assert t.meta["source"] == "sandbox", f"{path.name} is named as a recording but is not one"
    return t
