import pytest
from pydantic import ValidationError

from rada.core.settings import Settings

ALLOWED = ("dev", "test", "test-drive", "staging", "production")


def env(value: str) -> str:
    return Settings(environment=value, _env_file=None).environment


@pytest.mark.parametrize("value", ALLOWED)
def test_every_documented_environment_is_accepted(value):
    assert env(value) == value


@pytest.mark.parametrize("value", ["Production", " production ", "PRODUCTION", "Test-Drive"])
def test_case_and_padding_are_the_obvious_intent_and_are_honoured(value):
    assert env(value) == value.strip().lower()


@pytest.mark.parametrize("value", ["prodcution", "prod", "live", "", "production;", "productionx"])
def test_anything_outside_the_set_fails_at_start_up(value):
    """`environment` is not a label: `breach.select` refuses a fake breached-password checker and
    `sms.select` refuses an in-process cost meter when it is exactly "production". A value that merely looks
    like production would disable both guards while every dashboard stayed green, so an unrecognised value
    must stop the process instead."""
    with pytest.raises(ValidationError) as e:
        env(value)
    assert "production" in str(e.value), "the error names the values that are allowed"


def test_the_default_is_not_production():
    assert Settings(_env_file=None).environment == "dev"


def test_the_guarded_comparison_sees_a_normalised_value():
    """The guard compares against the exact string "production", so normalising here is what makes
    `RADA_ENVIRONMENT=Production` enforce it instead of silently behaving as development."""
    from rada.adapters.breach import select
    from rada.adapters.errors import AdapterConfigError

    with pytest.raises(AdapterConfigError) as e:
        select(Settings(environment="Production", breached_password_checker="fake", _env_file=None))
    assert e.value.code == "fake_breach_checker_in_production"
