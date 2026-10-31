"""A release installs rada into a venv, where `release_sha` cannot find the RELEASE marker beside the source, so
every log line read `"release":"dev"`. deploy.sh writes `RADA_RELEASE` into each release's `release.env`; each
radactl unit reads it after /etc/rada/env, optionally, so a rollback to a release without the file still starts."""

import re

import pytest

from tests.ops.conftest import REPO

SYSTEMD = REPO / "deploy" / "systemd"
RADACTL_UNITS = sorted(
    p.stem for p in SYSTEMD.glob("*.service") if re.search(r"(?m)^ExecStart=\S*/radactl ", p.read_text("utf-8"))
)


def test_the_radactl_units_are_found():
    assert {"rada-api", "rada-worker", "rada-listener", "rada-backup"} <= set(RADACTL_UNITS)


@pytest.mark.parametrize("unit", RADACTL_UNITS)
def test_every_radactl_unit_reads_the_release_after_the_shared_env(unit):
    text = (SYSTEMD / f"{unit}.service").read_text(encoding="utf-8")
    assert re.findall(r"(?m)^EnvironmentFile=(.+)$", text) == ["/etc/rada/env", "-/opt/rada/current/release.env"]


def test_deploy_writes_the_release_env_beside_the_marker():
    text = (REPO / "deploy" / "deploy.sh").read_text(encoding="utf-8")
    assert re.search(r"""(?m)^\s*printf 'RADA_RELEASE=%s\\n' "\$sha" > "\$target/release\.env"$""", text)
