import pytest

from rada.ops import cli, processes
from rada.worker import PartEnded


def test_radactl_worker_run_starts_the_worker_process(monkeypatch):
    ran = []
    monkeypatch.setattr(processes, "worker_main", lambda: ran.append(True))
    assert cli.main(["worker", "run"]) == 0
    assert ran == [True]


@pytest.mark.parametrize(
    "error",
    [ValueError("worker_jobs_off_unknown: alerts.job_purne"), PartEnded("worker_part_ended: sender")],
)
def test_a_refused_setting_or_a_part_that_ended_exits_1_with_the_reason_so_systemd_restarts_it(
    error, monkeypatch, capsys
):
    def ended():
        raise error

    monkeypatch.setattr(processes, "worker_main", ended)
    assert cli.main(["worker", "run"]) == 1
    assert capsys.readouterr().err == f"error: {error}\n"
