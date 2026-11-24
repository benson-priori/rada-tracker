import re

from dotenv import dotenv_values

from rada.core.settings import Settings
from tests.ops.conftest import REPO

CSP = (REPO / "apps" / "frontend" / "packages" / "web-bff" / "src" / "csp.ts").read_text(encoding="utf-8")
FIELD = Settings.model_fields["map_style_url"]


def constraint(name: str) -> object:
    return next(getattr(rule, name) for rule in FIELD.metadata if getattr(rule, name, None) is not None)


def test_the_api_and_the_web_draw_the_same_map_when_neither_host_sets_one():
    web_default = re.search(r'DEFAULT_MAP_STYLE_URL = "([^"]+)";', CSP)[1]
    example = dotenv_values(REPO / "deploy" / "env.example")["RADA_MAP_STYLE_URL"]
    assert FIELD.default == web_default == example


def test_the_api_and_the_web_accept_the_same_map_style_urls():
    web_pattern = re.search(r"const MAP_STYLE_URL =\s*/(.+)/;", CSP)[1].replace(r"\/", "/")
    assert constraint("pattern") == web_pattern
    assert f"value.length > {constraint('max_length')}" in CSP
