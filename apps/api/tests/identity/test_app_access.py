"""A sign-in code goes only to an account that can use the app asking for it: the owner app needs the owner kind,
the Fundi app the technician kind. Anyone else is emailed a notice in place of the code, and the answer on screen is
the same "sent" either way, so it tells nobody which addresses have which access. The session step checks again."""

import re

import pytest

from rada.identity.errors import AppAccessMissing, StaffOnlyAccount
from tests.identity.conftest import EMAIL, IP, PHONE, STAFF_EMAIL, UA, otp_code, sign_in

TECH_EMAIL = "fundi@rada.example"
DUAL_EMAIL = "tester@rada.example"


@pytest.fixture
def technician(store):
    return store.seed_user("technician", phone="+254733000222", email=TECH_EMAIL, role="in_house")


@pytest.fixture
def tester(store, tenant):
    """A staff account that was also given owner app access (the office's "Give owner app access")."""
    return store.seed_user(
        "staff",
        phone="+254744000333",
        email=DUAL_EMAIL,
        role="ops",
        memberships=[(tenant, "viewer", None)],
        also=[("owner_user", None)],
    )


def has_code(body: str) -> bool:
    """A six-digit run in the text a person reads; for HTML, the tags and their inline styles are dropped first."""
    visible = re.sub(r"<[^>]*>", " ", body)
    return re.search(r"\b\d{6}\b", visible) is not None


async def sent_mail(identity, email_gw, address, app):
    result = await identity.otp_send(address, IP, app)
    assert result.outcome == "sent" and result.send is not None and result.code is None
    await result.send()
    return email_gw.sent[-1]


@pytest.mark.parametrize(
    ("who", "address", "app"),
    [("staff", STAFF_EMAIL, "owner"), ("technician", TECH_EMAIL, "owner"), ("owner", EMAIL, "fundi")],
)
async def test_an_account_without_the_apps_kind_is_emailed_a_notice_not_a_code(
    identity, email, request, who, address, app
):
    request.getfixturevalue(who)
    mail = await sent_mail(identity, email, address, app)
    assert mail.to == address and mail.subject == "Rada — No sign-in code sent"
    assert not has_code(mail.body_text) and not has_code(mail.body_html)
    assert "does not have access" in mail.body_text


@pytest.mark.parametrize(("who", "address", "app"), [("owner", EMAIL, "owner"), ("technician", TECH_EMAIL, "fundi")])
async def test_an_account_with_the_apps_kind_gets_a_code_and_signs_in(identity, email, request, who, address, app):
    request.getfixturevalue(who)
    mail = await sent_mail(identity, email, address, app)
    assert has_code(mail.body_text)
    pair = await identity.otp_verify(address, otp_code(email), "web", ip=IP, user_agent=UA, app=app)
    assert pair.kind == "web"


async def test_a_staff_tester_with_owner_access_signs_in_to_the_owner_app(identity, email, tester):
    mail = await sent_mail(identity, email, DUAL_EMAIL, "owner")
    assert has_code(mail.body_text)
    pair = await identity.otp_verify(DUAL_EMAIL, otp_code(email), "web", ip=IP, user_agent=UA, app="owner")
    assert pair.kind == "web"


async def test_the_session_step_checks_the_app_again(identity, email, technician):
    """A code issued without naming the app (an older client) still cannot open the owner app for a technician, and
    the code is spent by the refusal."""
    mail = await sent_mail(identity, email, TECH_EMAIL, None)
    code = otp_code(email)
    assert has_code(mail.body_text)
    with pytest.raises(AppAccessMissing):
        await identity.otp_verify(TECH_EMAIL, code, "web", ip=IP, user_agent=UA, app="owner")


async def test_a_client_that_names_no_app_keeps_the_old_rule(identity, email, owner, staff, technician):
    """Builds that predate `app`: owner and technician accounts still sign in, a staff-only account still gets a code
    and is refused with staff_account, which those builds already explain."""
    assert (await sign_in(identity, email, email=EMAIL)).kind == "web"
    assert (await sign_in(identity, email, email=TECH_EMAIL)).kind == "web"
    with pytest.raises(StaffOnlyAccount):
        await sign_in(identity, email, email=STAFF_EMAIL)


async def test_the_notice_names_the_office_only_when_its_address_is_configured(store, sms, email, clock, wordings):
    from rada.identity.service import Identity
    from rada.identity.testing import FakeBreachChecker
    from tests.identity.conftest import settings_for_tests

    settings = settings_for_tests().model_copy(update={"office_app_url": "https://office.rada.example"})
    identity = Identity(
        store, sms, settings, email=email, clock=clock, breach_checker=FakeBreachChecker(), wordings=wordings
    )
    store.seed_user("staff", email=STAFF_EMAIL, role="ops")
    mail = await sent_mail(identity, email, STAFF_EMAIL, "owner")
    assert "https://office.rada.example" in mail.body_text and "https://office.rada.example" in mail.body_html


async def test_a_disabled_account_gets_no_code_whatever_it_holds(identity, email, store):
    store.seed_user("owner_user", phone=PHONE, email=EMAIL, status="disabled")
    result = await identity.otp_send(EMAIL, IP, "owner")
    assert result.outcome == "unknown_email" and result.send is None and email.sent == []
