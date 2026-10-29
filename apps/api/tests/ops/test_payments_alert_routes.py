"""Every check `payments.job_invariants` returns pages through alert 10 and has a row in the runbook's "Which check"
table. The worker labels the gauge with whatever names the procedure returns, so a name filter on the rule would
leave a new check unrouted, and a check the runbook does not name leaves the operator with no section to follow."""

import re
from pathlib import Path

API = Path(__file__).resolve().parents[2]
DOCS = API.parents[1] / "docs"
INVARIANTS = API / "db" / "procs" / "payments" / "040_job_invariants.sql"
CHECK = re.compile(r"return query select '([a-z0-9_]+)'::text")
ROW = re.compile(r"^\| (\d+) \|.*$", flags=re.MULTILINE)
TABLE_NAME = re.compile(r"^\| `([a-z0-9_]+)` \|", flags=re.MULTILINE)


def checks() -> set[str]:
    return set(CHECK.findall(INVARIANTS.read_text(encoding="utf-8")))


def rows_reading_the_gauge() -> list[tuple[str, str]]:
    text = (DOCS / "ops" / "alerts.md").read_text(encoding="utf-8")
    return [(m.group(1), m.group(0)) for m in ROW.finditer(text) if "rada_payments_invariant_ok" in m.group(0)]


def runbook_names() -> set[str]:
    text = (DOCS / "runbooks" / "money-invariant.md").read_text(encoding="utf-8")
    section = text.split("## Which check", 1)[1].split("\n## ", 1)[0]
    return set(TABLE_NAME.findall(section))


def test_the_procedure_returns_checks():
    assert len(checks()) >= 5, checks()


def test_one_paging_rule_reads_every_check():
    rows = rows_reading_the_gauge()
    assert [rule for rule, _ in rows] == ["10"], rows
    row = rows[0][1]
    assert "`min by (name) (rada_payments_invariant_ok) == 0`" in row, row
    assert "| Page |" in row and "docs/runbooks/money-invariant.md" in row, row


def test_the_runbook_names_every_check_and_no_other():
    assert runbook_names() == checks()
