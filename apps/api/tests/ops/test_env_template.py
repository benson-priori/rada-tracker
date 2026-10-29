import re
from pathlib import Path

import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.sms import select
from rada.adapters.sms.meter import MemoryCostMeter
from rada.core.settings import Settings

TEMPLATE = Path(__file__).resolve().parents[4] / "deploy" / "env.example"


def template() -> dict[str, str]:
    pairs = {}
    for line in TEMPLATE.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            pairs[key] = value
    return pairs


def test_the_template_selects_the_billable_sms_host():
    values = template()
    assert values["RADA_SMS_GATEWAY"] == "africastalking"
    assert values["RADA_AT_ENVIRONMENT"] == "production"


@pytest.mark.parametrize("environment", ["test-drive", "staging"])
def test_the_template_sms_host_refuses_an_in_memory_meter_in_every_environment(environment):
    """`env.example` says real Africa's Talking keys need the durable meter whatever RADA_ENVIRONMENT says, and
    the prototype advice is to run as test-drive or staging. This holds the template to the guard."""
    values = template()
    settings = Settings(
        sms_gateway=values["RADA_SMS_GATEWAY"],
        at_environment=values["RADA_AT_ENVIRONMENT"],
        at_username="u",
        at_api_key="k",
        environment=environment,
        _env_file=None,
    )
    with pytest.raises(AdapterConfigError) as e:
        select(settings, meter=MemoryCostMeter(), purpose="notice")
    assert e.value.code == "memory_meter"


def test_every_worker_default_the_template_shows_is_the_default_in_the_code():
    shown = dict(re.findall(r"^# (RADA_WORKER_[A-Z_]+)=(.*)$", TEMPLATE.read_text(encoding="utf-8"), re.M))
    assert len(shown) >= 10
    for key, raw in shown.items():
        field = key.removeprefix("RADA_").lower()
        assert field in Settings.model_fields, key
        assert getattr(Settings(_env_file=None, **{field: raw}), field) == Settings.model_fields[field].default, key
