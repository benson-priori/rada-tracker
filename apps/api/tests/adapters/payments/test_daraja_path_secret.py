"""Every Daraja callback's path secret comes from one key, so a new till needs no env edit, and each is bound to its
purpose: one shortcode's secret never opens another's door, nor a status door. The URLs built from them pass
Safaricom's rules."""

import re
import secrets

import pytest
from pydantic import ValidationError

from rada.adapters.errors import AdapterConfigError
from rada.adapters.payments.daraja import (
    CALLBACK_PATHS,
    FORBIDDEN_URL_WORDS,
    billing_path_secret,
    c2b_path_secret,
    callback_base,
    callback_urls,
    pull_path_secret,
    status_path_secret,
)
from rada.adapters.payments.port import PaymentPermanent, validate_callback_url
from rada.core.settings import Settings


def test_a_derived_secret_is_64_lowercase_hex_so_it_never_holds_a_word_daraja_refuses():
    key = secrets.token_urlsafe(32)
    for secret in (c2b_path_secret(key, "5123456"), pull_path_secret(key), status_path_secret(key, "result")):
        assert re.fullmatch(r"[0-9a-f]{64}", secret)
        assert not [word for word in FORBIDDEN_URL_WORDS if word in secret]


def test_one_shortcodes_secret_is_refused_on_another_and_on_pull():
    key = secrets.token_urlsafe(32)
    assert c2b_path_secret(key, "5123456") == c2b_path_secret(key, "5123456")
    assert c2b_path_secret(key, "5123456") != c2b_path_secret(key, "5123457")
    assert c2b_path_secret(key, "5123456") != pull_path_secret(key)
    assert c2b_path_secret(key, "5123456") != billing_path_secret(key, "5123456")
    assert c2b_path_secret(key, "5123456") != c2b_path_secret(secrets.token_urlsafe(32), "5123456")
    status = {status_path_secret(key, "result"), status_path_secret(key, "timeout")}
    others = {pull_path_secret(key), c2b_path_secret(key, "5123456"), billing_path_secret(key, "5123456")}
    assert len(status) == 2 and not status & others


@pytest.mark.parametrize("key", [None, "", "   "])
def test_no_key_derives_no_secret_so_the_guard_refuses_every_call(key):
    assert c2b_path_secret(key, "5123456") == ""
    assert pull_path_secret(key) == ""
    assert status_path_secret(key, "result") == status_path_secret(key, "timeout") == ""


def test_the_key_takes_the_client_ip_secrets_length_and_charset_and_the_error_never_shows_it():
    assert Settings(daraja_webhook_key=secrets.token_urlsafe(32), _env_file=None).daraja_webhook_key
    assert Settings(daraja_webhook_key="", _env_file=None).daraja_webhook_key is not None
    short = secrets.token_hex(8)
    for bad in (short, secrets.token_hex(20) + " " + secrets.token_hex(20)):
        with pytest.raises(ValidationError) as caught:
            Settings(daraja_webhook_key=bad, _env_file=None)
        assert "32 to 256" in str(caught.value)
        assert bad not in str(caught.value)


def test_every_callback_url_passes_darajas_rules_and_carries_its_doors_secret():
    key = secrets.token_urlsafe(32)
    urls = dict(callback_urls("https://api.rada.example/rada", key, c2b=["5123456"], billing=["4001234"]))
    at = "https://api.rada.example/rada/payments"
    c2b, billing = c2b_path_secret(key, "5123456"), billing_path_secret(key, "4001234")
    assert urls == {
        "status result": f"{at}/status/result/{status_path_secret(key, 'result')}",
        "status timeout": f"{at}/status/timeout/{status_path_secret(key, 'timeout')}",
        "pull": f"{at}/pull/{pull_path_secret(key)}",
        "c2b 5123456 confirmation": f"{at}/c2b/5123456/{c2b}",
        "c2b 5123456 validation": f"{at}/c2b/5123456/{c2b}/validate",
        "billing 4001234 confirmation": f"{at}/billing/4001234/{billing}",
        "billing 4001234 validation": f"{at}/billing/4001234/{billing}/validate",
    }
    assert all(validate_callback_url(url, FORBIDDEN_URL_WORDS) for url in urls.values())
    assert len(CALLBACK_PATHS) == 7


@pytest.mark.parametrize("key", [None, "", "   "])
def test_no_key_builds_no_callback_url(key):
    with pytest.raises(PaymentPermanent) as caught:
        callback_urls("https://api.rada.example", key)
    assert caught.value.code == "callback_not_configured"


@pytest.mark.parametrize(
    "base",
    [
        "http://api.rada.example",
        "https://someone@api.rada.example",
        "https://api.rada.example/?next=1",
        "https://api.rada.example/#top",
        "https://mpesa.rada.example",
        "api.rada.example",
    ],
)
def test_a_base_url_safaricom_would_refuse_stops_start_up(base):
    with pytest.raises(AdapterConfigError) as caught:
        callback_base(base)
    assert caught.value.code == "bad_callback_base_url"


def test_a_base_url_is_kept_without_its_trailing_slash_and_unset_is_none():
    assert callback_base("https://api.rada.example/") == "https://api.rada.example"
    assert callback_base(None) is None and callback_base("") is None
