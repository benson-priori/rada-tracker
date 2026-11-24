"""Rada's nginx access logs never hold a provider callback's path secret.

Daraja and Africa's Talking post to paths under /payments/ and /webhooks/ whose later segments carry the shortcode
and the secret the webhook guard compares, so the log keeps only the first two segments of those paths. Every Rada
site logs to its own file in rada_json, so no Rada path reaches the shared droplet's default access log.
"""

import re
import secrets

import pytest

from tests.ops.nginx_conf import NGINX, parse, servers, walk

SITES = ("rada-http.conf", "rada-api.conf", "rada-web.conf")
RAW_PATH_VARIABLES = {"uri", "request_uri", "request", "args", "query_string", "document_uri"}


def log_format():
    for words, _ in parse(NGINX / "rada-00-log.conf"):
        if words[:2] == ["log_format", "rada_json"]:
            return "".join(words[2:])
    raise AssertionError("rada-00-log.conf does not define rada_json")


def logged_path(uri):
    maps = [c for w, c in parse(NGINX / "rada-00-log.conf") if w == ["map", "$uri", "$rada_log_path"]]
    assert len(maps) == 1
    default = None
    for (source, value), _ in maps[0]:
        if source == "default":
            default = value
            continue
        assert source.startswith("~"), "only regex entries are expected"
        flags = re.IGNORECASE if source.startswith("~*") else 0
        match = re.search(source.lstrip("~*"), uri, flags)
        if match:
            return re.sub(r"\$(\d)", lambda ref, found=match: found.group(int(ref.group(1))), value)
    assert default == "$uri"
    return uri


def test_the_log_records_the_redacted_path_and_no_raw_one():
    names = set(re.findall(r"\$(\w+)", log_format()))
    assert "rada_log_path" in names
    assert not names & RAW_PATH_VARIABLES


@pytest.mark.parametrize(
    ("path", "logged"),
    [
        ("/payments/c2b/{code}/{secret}", "/payments/c2b/-"),
        ("/payments/c2b/{code}/{secret}/validate", "/payments/c2b/-"),
        ("/payments/status/result/{secret}", "/payments/status/-"),
        ("/payments/status/timeout/{secret}", "/payments/status/-"),
        ("/payments/pull/{secret}", "/payments/pull/-"),
        ("/webhooks/sms/africastalking/{secret}", "/webhooks/sms/-"),
        ("/Payments/C2B/{code}/{secret}", "/Payments/C2B/-"),
    ],
)
def test_a_callback_path_is_logged_without_its_shortcode_or_secret(path, logged):
    secret = secrets.token_urlsafe(24)
    assert logged_path(path.format(code="600000", secret=secret)) == logged


@pytest.mark.parametrize("uri", ["/healthz", "/v1/vehicles", "/payments", "/payments/c2b", "/v1/payments/inbox"])
def test_other_paths_are_logged_as_they_are(uri):
    assert logged_path(uri) == uri


@pytest.mark.parametrize("name", SITES)
def test_every_site_logs_to_its_own_file_in_rada_json(name):
    for server in servers(name):
        assert [w[0] for w, _ in server].count("access_log") == 1, f"{name}: a server without its own access log"
    for words, _ in walk(parse(NGINX / name)):
        if words[0] == "access_log":
            assert words[1].startswith("/var/log/nginx/rada-") and words[2:] == ["rada_json"], " ".join(words)
