"""Every series an alert rule reads is one the code exports and the catalogue lists. A rule on a name nothing
exports never fires and never errors, which is how the restart-loop and partition rules, and the first draft of
the out-of-order rule, stayed silent."""

import re
from pathlib import Path
from types import SimpleNamespace

from rada.ops.metrics import DbPoolCollector, ListenerCollector, Metrics
from rada.worker.compose import ENGINE_OUTCOMES, NOTICE_LOOP, NOTICE_OUTCOMES, SENDER_OUTCOMES
from rada.worker.jobs import LEARNING_LOOP, LEARNING_OUTCOMES, RERUN_LOOP, RERUN_OUTCOMES
from rada.worker.metrics import WorkerMetrics

DOCS = Path(__file__).resolve().parents[4] / "docs" / "ops"
SERIES = re.compile(r"\brada_[a-z0-9_]+")
ROLES = {"rada_listener", "rada_api", "rada_worker", "rada_owner"}
HISTOGRAM_SUFFIXES = ("_bucket", "_count", "_sum")
REQUESTED: dict[str, str] = {}


class Pool:
    def get_size(self):
        return 1

    def get_idle_size(self):
        return 1

    def get_max_size(self):
        return 2


def exported() -> set[str]:
    ops = Metrics("worker")
    WorkerMetrics(ops)
    ops.registry.register(ListenerCollector(SimpleNamespace(active=0, sessions=(), per_ip=(), stats={})))
    ops.registry.register(DbPoolCollector(SimpleNamespace(pool=Pool())))
    return {f.name + "_total" if f.type == "counter" else f.name for f in ops.registry.collect()}


def read(text: str, real: set[str]) -> set[str]:
    names = set()
    for name in set(SERIES.findall(text)) - ROLES:
        for suffix in HISTOGRAM_SUFFIXES:
            if name.endswith(suffix) and name.removesuffix(suffix) in real:
                name = name.removesuffix(suffix)
        names.add(name)
    return names


def catalogue() -> set[str]:
    text = (DOCS / "metrics.md").read_text(encoding="utf-8")
    return set(re.findall(r"^\| `(rada_[a-z0-9_]+)`", text, flags=re.MULTILINE))


def test_every_series_an_alert_reads_is_exported_or_owed_by_a_named_session():
    real = exported()
    alerted = read((DOCS / "alerts.md").read_text(encoding="utf-8"), real)
    assert alerted - real - REQUESTED.keys() == set()


def test_every_series_an_alert_reads_is_in_the_catalogue():
    real = exported()
    alerted = read((DOCS / "alerts.md").read_text(encoding="utf-8"), real)
    assert alerted - catalogue() == set()


def test_every_worker_outcome_an_alert_reads_is_created_at_zero():
    """`increase()` sees nothing on a series that does not exist yet, so a rule on an outcome the loop never
    creates at start stays silent through its first occurrence, or for ever if the label is misspelt."""
    created = {
        "sender": set(SENDER_OUTCOMES),
        "engine": set(ENGINE_OUTCOMES),
        NOTICE_LOOP: set(NOTICE_OUTCOMES),
        RERUN_LOOP: set(RERUN_OUTCOMES),
        LEARNING_LOOP: set(LEARNING_OUTCOMES),
    }
    text = (DOCS / "alerts.md").read_text(encoding="utf-8")
    read = re.findall(r'loop="(\w+)",outcome=~?"([^"]+)"', text)
    assert {loop for loop, _ in read} == set(created)
    for loop, outcomes in read:
        assert set(outcomes.replace(r"\|", "|").split("|")) <= created[loop], (loop, outcomes)
