import re

import pytest

from tests.ops.conftest import REPO

SYSTEMD = REPO / "deploy" / "systemd"


@pytest.mark.parametrize("unit", ["rada-web-owner", "rada-web-office"])
def test_a_web_unit_stopped_by_sigterm_ends_inactive_not_failed(unit):
    """Next's standalone server exits 143 on SIGTERM, which systemd counts as a failure unless told otherwise, so
    every stop or rollback would leave the web units in `systemctl --failed`."""
    text = (SYSTEMD / f"{unit}.service").read_text(encoding="utf-8")
    assert re.findall(r"(?m)^KillSignal=(.+)$", text) == ["SIGTERM"]
    assert re.findall(r"(?m)^SuccessExitStatus=(.+)$", text) == ["143"]
