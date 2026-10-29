"""One rule for the code a failure is recorded under (outbox parks, notice marks, intake verdicts, logs): the
error's own code when it has a valid one, else its type in snake case, and never the message."""

import pytest

from rada.adapters.payments import PaymentPermanent
from rada.core.errors import CODE_GRAMMAR, Conflict, DbBusy, error_code


class HTTPStatusError(Exception):
    pass


class ResetByPeer(OSError):
    pass


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (Conflict("the row is parsed", code="inbox_state"), "inbox_state"),
        (DbBusy("DeadlockDetectedError"), "db_busy"),
        (PaymentPermanent("bad_json", "payload is not valid JSON"), "bad_json"),
        (RuntimeError("geocoder down: key=abc123"), "runtime_error"),
        (HTTPStatusError("500"), "http_status_error"),
        (ResetByPeer(), "reset_by_peer"),
        (OSError(), "os_error"),
        (TimeoutError(), "timeout_error"),
    ],
)
def test_the_code_is_the_errors_own_else_its_type(error, code):
    assert error_code(error) == code


def test_a_code_outside_the_grammar_falls_back_to_the_type_and_the_message_never_leaks():
    odd = Conflict("x", code="Not-A-Code +254712345678")
    assert error_code(odd) == "conflict"
    assert "254712345678" not in error_code(odd)


@pytest.mark.parametrize("name", ["A" * 200, "_Private", "X9Y", "ÄrgerError"])
def test_every_result_fits_the_grammar_the_database_enforces(name):
    assert CODE_GRAMMAR.fullmatch(error_code(type(name, (Exception,), {})()))
