"""Request model hardening. Enforces REVIEW R1.1, R1.2, R1.3, R1.5, R9.3."""

import importlib
import inspect
import pkgutil

import pytest
from pydantic import BaseModel, ValidationError

import rada.api
from rada.api.security import models
from rada.api.security.models import OtpSendIn, OtpVerifyIn, PhoneChangeIn, Plate, ResponseModel, StrictModel
from tests.security.conftest import OWNER_EMAIL, ProfileIn, bearer, otp_login


def every_model_under_rada_api():
    found = []
    for mod in pkgutil.walk_packages(rada.api.__path__, rada.api.__name__ + "."):
        module = importlib.import_module(mod.name)
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, BaseModel)
                and obj.__module__ == module.__name__
                and obj not in (StrictModel, ResponseModel)
            ):
                found.append(obj)
    return found


def test_every_request_and_response_model_forbids_extra_fields():
    found = every_model_under_rada_api()
    assert found, "no models discovered"
    for model in found:
        assert model.model_config.get("extra") == "forbid", model
        assert issubclass(model, (StrictModel, ResponseModel)), model


async def test_unknown_fields_are_400_and_not_echoed(client, world):
    tokens = await otp_login(client, world)
    r = await client.patch(
        "/profile", json={"name": "Maina", "role": "owner", "tenant_id": str(world.t2)}, headers=bearer(tokens)
    )
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "invalid"
    paths = {f["path"] for f in err["fields"]}
    assert "body.role" in paths and "body.tenant_id" in paths
    assert "Maina" not in r.text and str(world.t2) not in r.text and "input" not in err
    r = await client.patch("/profile", json={"name": "Maina"}, headers=bearer(tokens))
    assert r.status_code == 204


async def test_server_owned_fields_on_auth_models_are_rejected(client, world):
    r = await client.post("/auth/otp/send", json={"email": OWNER_EMAIL, "user_id": "x", "kind": "staff"})
    assert r.status_code == 400 and world.email.sent == []
    r = await client.post("/auth/otp/verify", json={"email": OWNER_EMAIL, "code": "123456", "role": "owner"})
    assert r.status_code == 400


def test_phone_validator_normalises_kenyan_numbers_and_rejects_others():
    assert PhoneChangeIn(phone="0712 345 678").phone == "+254712345678"
    assert PhoneChangeIn(phone="254712345678").phone == "+254712345678"
    assert PhoneChangeIn(phone="+254 112 345 678").phone == "+254112345678"
    for bad in ("+14155550100", "0812345678", "+2547123456", "+254712345678901", "abc", "+254712345678; DROP"):
        with pytest.raises(ValidationError):
            PhoneChangeIn(phone=bad)


def test_plate_validator():
    from pydantic import TypeAdapter

    plate = TypeAdapter(Plate)
    for typed in (" kdk  412b ", "kdk412b", "KDK412B", "KDK\t412B", " kdk 412b "):
        assert plate.validate_python(typed) == "KDK 412B", typed
    for bad in ("KDK412", "ABC 123D", "KDK 1234B", "kdk 412b; drop", "KDK-412B", "KD 412B", "KDK 412", "KDK 412B\nX"):
        with pytest.raises(ValidationError):
            plate.validate_python(bad)


def test_code_and_token_shapes():
    OtpSendIn(email=OWNER_EMAIL)
    OtpVerifyIn(email=OWNER_EMAIL, code="123456")
    for bad in ("12345", "1234567", "12345a", "12 456"):
        with pytest.raises(ValidationError):
            OtpVerifyIn(email=OWNER_EMAIL, code=bad)
    with pytest.raises(ValidationError):
        OtpVerifyIn(email=OWNER_EMAIL, code="123456", device_secret="rada_at_" + "a" * 43)
    with pytest.raises(ValidationError):
        models.StaffTotpIn(login_token="rada_rt_" + "a" * 43, code="123456")


def test_strict_model_strips_and_bounds_strings():
    assert ProfileIn(name="  Maina ").name == "Maina"
    with pytest.raises(ValidationError):
        ProfileIn(name="x" * 81)
    with pytest.raises(ValidationError):
        ProfileIn(name="")
