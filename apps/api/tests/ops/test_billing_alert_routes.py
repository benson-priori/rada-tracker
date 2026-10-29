"""Every billing check routes to exactly one alert rule or to the dashboard only, and every name a rule or the
runbook reads is one `billing.job_invariants` returns. A misspelt name in rule 47's exclusion pages twice or not at
all, and a check the runbook does not name leaves the operator with no section to follow."""

import re
from pathlib import Path

from rada.worker.jobs import BILLING_CHECKS

DOCS = Path(__file__).resolve().parents[4] / "docs"
ROW = re.compile(r"^\| (\d+) \|.*$", flags=re.MULTILINE)
MATCHER = re.compile(r'rada_billing_invariant_failing\{check(=~|!~|=)"([^"]+)"\}')
NAME = re.compile(r"[a-z0-9_]+")
TICKED = re.compile(r"`([a-z0-9_]+)`")
PAGES = {
    "paid_mismatch",
    "net_mismatch",
    "receipt_overallocated",
    "period_chain_broken",
    "allocation_misplaced",
    "cut_credit_mismatch",
    "paybill_advertised_1h",
    "statement_pull_late_30m",
}


def alerts() -> str:
    return (DOCS / "ops" / "alerts.md").read_text(encoding="utf-8")


def matchers() -> list[tuple[str, str, list[str]]]:
    return [
        (row.group(1), op, pattern.replace(r"\|", "|").split("|"))
        for row in ROW.finditer(alerts())
        for op, pattern in MATCHER.findall(row.group(0))
    ]


def routes(found: list[tuple[str, str, list[str]]], check: str) -> list[str]:
    return [rule for rule, op, names in found if (check in names) != (op == "!~")]


def dashboard_only() -> set[str]:
    line = re.search(r"^- \*\*Dashboard only\.\*\* (.*?) route to no rule", alerts(), flags=re.MULTILINE | re.DOTALL)
    assert line, "alerts.md has no Dashboard only line"
    return set(TICKED.findall(line.group(1)))


def runbook_names() -> set[str]:
    text = (DOCS / "runbooks" / "billing-runs.md").read_text(encoding="utf-8")
    return set(TICKED.findall(text.split("## Which section", 1)[1].split("\n## ", 1)[0]))


def test_every_name_a_rule_matches_is_a_check():
    found = matchers()
    assert found, "no rule reads rada_billing_invariant_failing"
    for rule, _, names in found:
        assert all(NAME.fullmatch(n) for n in names), (rule, names)
        assert set(names) <= set(BILLING_CHECKS), (rule, set(names) - set(BILLING_CHECKS))


def test_every_check_routes_to_one_rule_or_the_dashboard():
    found, dashboard = matchers(), dashboard_only()
    assert dashboard <= set(BILLING_CHECKS), dashboard - set(BILLING_CHECKS)
    for check in BILLING_CHECKS:
        assert len(routes(found, check)) == (0 if check in dashboard else 1), (check, routes(found, check))


def test_each_dashboard_only_check_has_a_routed_1h_twin():
    found = matchers()
    for check in dashboard_only():
        twin = check.removesuffix("_7d") + "_1h"
        assert check.endswith("_7d") and twin in BILLING_CHECKS, check
        assert len(routes(found, twin)) == 1, twin


def test_the_checks_that_page_route_to_a_page_rule_and_no_other_does():
    found = matchers()
    severity = {m.group(1): m.group(0).split(" | ")[-2] for m in ROW.finditer(alerts())}
    assert set(BILLING_CHECKS) >= PAGES, PAGES - set(BILLING_CHECKS)
    for check in BILLING_CHECKS:
        got = {severity[rule] for rule in routes(found, check)}
        assert (got == {"Page"}) if check in PAGES else ("Page" not in got), (check, got)


def test_the_runbook_names_every_check_and_no_other():
    assert runbook_names() == set(BILLING_CHECKS)
