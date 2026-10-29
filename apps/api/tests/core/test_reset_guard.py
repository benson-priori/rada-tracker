import pytest

from rada.ops.migrate import check_reset_target

DEV = 54329


@pytest.mark.parametrize(
    "dsn",
    ["postgresql://postgres@127.0.0.1:54329/postgres", "postgresql://postgres@localhost:54329/postgres"],
)
def test_the_dev_instance_may_be_reset(dsn):
    check_reset_target(dsn, DEV, allow_other_port=False)


@pytest.mark.parametrize(
    "dsn",
    ["postgresql://postgres@127.0.0.1:5432/postgres", "postgresql://postgres@127.0.0.1/postgres"],
)
def test_another_local_instance_is_refused_unless_explicitly_allowed(dsn):
    with pytest.raises(RuntimeError, match="port 54329"):
        check_reset_target(dsn, DEV, allow_other_port=False)
    check_reset_target(dsn, DEV, allow_other_port=True)


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://postgres@db.example.com:54329/postgres",
        "postgresql://postgres@10.0.0.5:5432/postgres",
        "postgresql://postgres@127.0.0.1.attacker.example:54329/postgres",
    ],
)
def test_a_remote_host_is_refused_even_when_allowed(dsn):
    with pytest.raises(RuntimeError, match="local only"):
        check_reset_target(dsn, DEV, allow_other_port=True)
