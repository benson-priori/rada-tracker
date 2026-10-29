"""No metric label may identify a vehicle or a person. Enforces REVIEW R8.1 for the metrics surface, which
travels further than logs: `deploy/alloy.config` scrapes `/metrics` and remote-writes to Grafana Cloud, so a
label value leaves the droplet to a third party with no tenant scoping.

Agreed with the app session (board, 2026-10-16): per-vehicle series are labelled by vehicle UUID, never by
plate. Ops renamed the `rada_positions_lag_seconds` label on 2026-10-17 and recorded the reasoning in
`docs/ops/metrics.md`, so this file is now a regression test rather than a pending request.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
METRICS = ROOT / "apps" / "api" / "rada" / "ops" / "metrics.py"
TEXT = METRICS.read_text(encoding="utf-8")

FORBIDDEN_LABELS = frozenset({"plate", "phone", "msisdn", "email", "imei", "name", "trans_id", "account_ref", "peer"})
LABEL_LIST = re.compile(r"\[((?:\s*\"[a-z_]+\"\s*,?)+)\]")


def declared_labels() -> set[str]:
    found: set[str] = set()
    for match in LABEL_LIST.finditer(TEXT):
        found.update(re.findall(r"\"([a-z_]+)\"", match.group(1)))
    return found


def test_the_metrics_module_declares_labels_we_can_read():
    labels = declared_labels()
    assert {"state", "job", "result", "consumer", "gateway", "status"} <= labels, labels


def test_no_metric_label_identifies_a_vehicle_or_a_person():
    """Ops renamed `rada_positions_lag_seconds`' label from `plate` to `vehicle_id` on 2026-10-17, so this is
    a plain regression test now rather than an expected failure: a plate reappearing in a label must fail
    loudly, which an xfail condition computed from the file would have absorbed."""
    offenders = sorted(declared_labels() & FORBIDDEN_LABELS)
    assert offenders == [], f"metric labels carrying PII: {offenders}"


def test_identifying_values_are_not_interpolated_into_metric_names():
    assert not re.search(r'(Counter|Gauge|Histogram)\(\s*f"', TEXT), "metric names must be literals"
