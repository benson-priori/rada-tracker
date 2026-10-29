import contextlib
import json
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx

SCRUBBED = "<scrubbed>"
DECODED_AWAY = {"content-encoding", "content-length", "transfer-encoding"}
RAISES = {
    "ReadTimeout": httpx.ReadTimeout,
    "ConnectError": httpx.ConnectError,
    "ConnectTimeout": httpx.ConnectTimeout,
    "RemoteProtocolError": httpx.RemoteProtocolError,
    "WriteTimeout": httpx.WriteTimeout,
}


def _request_form(request: httpx.Request) -> dict[str, str]:
    content_type = request.headers.get("content-type", "")
    if "application/x-www-form-urlencoded" not in content_type:
        return {}
    return {k: v[-1] for k, v in parse_qs(request.content.decode(), keep_blank_values=True).items()}


def _match_values(expected: dict[str, Any], actual: dict[str, Any], what: str) -> None:
    for key, want in expected.items():
        assert key in actual, f"{what} missing field {key!r}; got {sorted(actual)}"
        if want == SCRUBBED:
            assert actual[key], f"{what} field {key!r} is empty"
        else:
            assert actual[key] == want, f"{what} field {key!r}: expected {want!r}, got {actual[key]!r}"


class ReplayTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.queue: list[dict[str, Any]] = []
        self.played: list[httpx.Request] = []
        self.meta: dict[str, Any] = {}

    def load(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data.get("recorded_at") and data.get("source"), f"{path.name} must carry recorded_at and source"
        self.meta = {k: v for k, v in data.items() if k != "interactions"}
        self.queue = list(data["interactions"])

    def feed(self, interactions: list[dict[str, Any]], source: str = "computed-in-test") -> None:
        """Queue interactions built in the test instead of read from a cassette file.

        Used where a stored fixture would be a liability rather than documentation: the
        Have I Been Pwned range response is a table of password hash suffixes and counts,
        so the test derives the few lines it needs and nothing resembling a credential
        dump is kept in the repository. Provenance still travels in `meta`.
        """
        self.meta = {"recorded_at": date.today().isoformat(), "source": source}
        self.queue = list(interactions)

    def exhausted(self) -> bool:
        return not self.queue

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        assert self.queue, f"unexpected request {request.method} {request.url} (cassette exhausted)"
        interaction = self.queue.pop(0)
        self.played.append(request)
        expected = interaction["request"]
        assert request.method == expected["method"], f"expected {expected['method']}, got {request.method}"
        url = httpx.URL(expected["url"])
        assert (request.url.scheme, request.url.host, request.url.path) == (url.scheme, url.host, url.path), (
            f"expected {expected['url']}, got {request.url}"
        )
        if "query" in expected:
            _match_values(expected["query"], dict(request.url.params), "query")
        if "form" in expected:
            _match_values(expected["form"], _request_form(request), "form")
        if "json" in expected:
            body, want = json.loads(request.content or b"null"), expected["json"]
            if isinstance(body, dict) and isinstance(want, dict):
                assert sorted(body) == sorted(want), f"json fields: expected {sorted(want)}, got {sorted(body)}"
                _match_values(want, body, "json")
            else:
                assert body == want, "json body differs"
        for header in expected.get("headers_present", []):
            assert request.headers.get(header), f"header {header} missing"
        for header, value in expected.get("headers", {}).items():
            assert request.headers.get(header) == value, f"header {header}: expected {value!r}"
        response = interaction["response"]
        if "raise" in response:
            raise RAISES[response["raise"]]("replayed failure", request=request)
        kwargs: dict[str, Any] = {"headers": response.get("headers", {}), "request": request}
        if "json" in response:
            return httpx.Response(response["status"], json=response["json"], **kwargs)
        return httpx.Response(response["status"], text=response.get("text", ""), **kwargs)


class RecordingTransport(httpx.AsyncBaseTransport):
    """Records real exchanges as a cassette; scrubbed request fields and headers keep only their presence."""

    def __init__(
        self,
        scrub_fields: tuple[str, ...] = ("username",),
        scrub_headers: tuple[str, ...] = ("apikey", "authorization"),
        scrub_response_fields: tuple[str, ...] = ("access_token",),
    ):
        self.inner = httpx.AsyncHTTPTransport()
        self.scrub_fields = scrub_fields
        self.scrub_headers = scrub_headers
        self.scrub_response_fields = scrub_response_fields
        self.interactions: list[dict[str, Any]] = []

    def _scrub(self, values: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
        return {k: SCRUBBED if k in fields else v for k, v in values.items()}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self.inner.handle_async_request(request)
        await response.aread()
        rec_request: dict[str, Any] = {"method": request.method, "url": str(request.url.copy_with(query=None))}
        if request.url.params:
            rec_request["query"] = self._scrub(dict(request.url.params), self.scrub_fields)
        form = _request_form(request)
        if form:
            rec_request["form"] = self._scrub(form, self.scrub_fields)
        elif request.content:
            with contextlib.suppress(ValueError):
                body = json.loads(request.content)
                rec_request["json"] = self._scrub(body, self.scrub_fields) if isinstance(body, dict) else body
        rec_request["headers_present"] = [h for h in request.headers if h.lower() in self.scrub_headers]
        rec_response: dict[str, Any] = {
            "status": response.status_code,
            "headers": {"content-type": response.headers.get("content-type", "")},
        }
        try:
            payload = json.loads(response.content)
            rec_response["json"] = (
                self._scrub(payload, self.scrub_response_fields) if isinstance(payload, dict) else payload
            )
        except ValueError:
            rec_response["text"] = response.content.decode(errors="replace")
        self.interactions.append({"request": rec_request, "response": rec_response})
        headers = [(k, v) for k, v in response.headers.multi_items() if k.lower() not in DECODED_AWAY]
        return httpx.Response(response.status_code, headers=headers, content=response.content, request=request)

    def dumps(self, source: str = "sandbox") -> str:
        data = {"recorded_at": date.today().isoformat(), "source": source, "interactions": self.interactions}
        return json.dumps(data, indent=2) + "\n"

    def dump(self, path: Path, source: str = "sandbox") -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.dumps(source).encode("utf-8"))

    async def aclose(self) -> None:
        await self.inner.aclose()
