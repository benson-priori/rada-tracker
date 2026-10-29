import asyncio
import ipaddress
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from rada.adapters.errors import AdapterConfigError, AdapterError, Indeterminate, Permanent, Temporary

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_TIMEOUT = httpx.Timeout(connect=2.0, read=10.0, write=10.0, pool=2.0)
ATTEMPT_DEADLINE = 15.0
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
AMBIGUOUS_STATUS = frozenset({500, 502, 504})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class SsrfBlocked(Permanent):
    code = "ssrf_blocked"


@dataclass(frozen=True)
class ErrorFamily:
    temporary: type[AdapterError] = Temporary
    permanent: type[AdapterError] = Permanent
    indeterminate: type[AdapterError] = Indeterminate


GENERIC = ErrorFamily()


_NUMERIC_HOST = re.compile(r"(?:0x[0-9a-f]*|[0-9]+)(?:\.(?:0x[0-9a-f]*|[0-9]+))*\.?")


def _is_ip(host: str) -> bool:
    """Canonical IP literals, and the shorthand a resolver also takes as one (`127.1`, `2130706433`, `0x7f.1`)."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return _NUMERIC_HOST.fullmatch(host) is not None
    return True


def _redacted(url: str) -> str:
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl()


def check_url(url: str, allow: Iterable[str]) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    allowed = {h.lower() for h in allow}
    if parts.scheme not in ("http", "https") or not host:
        raise AdapterConfigError("bad_base_url", f"base URL must be http(s) with a host, got {_redacted(url)!r}")
    if parts.username or parts.password:
        raise AdapterConfigError("bad_base_url", "base URL must not carry credentials")
    loopback = host in LOOPBACK
    if parts.scheme == "http" and not loopback:
        raise AdapterConfigError("bad_base_url", f"plain http is only allowed to loopback, not {host}")
    if not loopback and _is_ip(host):
        raise AdapterConfigError("bad_base_url", f"IP literal hosts are not allowed: {host}")
    if host not in allowed:
        raise AdapterConfigError("host_not_allowed", f"{host} is not in the allowlist {sorted(allowed)}")
    return url


def client(
    base_url: str,
    allow: Iterable[str],
    *,
    headers: Mapping[str, str] | None = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
    transport: httpx.AsyncBaseTransport | None = None,
    auth: httpx.Auth | tuple[str, str] | None = None,
) -> httpx.AsyncClient:
    allowed = frozenset(h.lower() for h in allow)
    check_url(base_url, allowed)

    async def guard(request: httpx.Request) -> None:
        host = (request.url.host or "").lower()
        if request.url.scheme not in ("http", "https") or host not in allowed:
            raise SsrfBlocked(message=f"request to {host!r} is outside the allowlist")

    return httpx.AsyncClient(
        base_url=base_url,
        headers=dict(headers or {}),
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
        auth=auth,
        event_hooks={"request": [guard]},
    )


def _http_date(raw: str) -> datetime:
    when = parsedate_to_datetime(raw)
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds from `Retry-After`, as delay-seconds or as an HTTP date measured from the response's own `Date`."""
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        pass
    sent = response.headers.get("date")
    try:
        origin = _http_date(sent) if sent else datetime.now(UTC)
        return (_http_date(raw) - origin).total_seconds()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def _safe(response: httpx.Response) -> bool:
    try:
        return response.request.method.upper() in SAFE_METHODS
    except RuntimeError:
        return False


def check_status(response: httpx.Response, errors: ErrorFamily = GENERIC) -> None:
    """Map a non-2xx answer onto the port's outcome classes.

    A 500, 502 or 504 to a non-safe request may come after the provider acted (a gateway that timed out
    upstream, a crash after the commit), so it is `Indeterminate`: never resent, settled as spent, reconciled.
    """
    status = response.status_code
    if 200 <= status < 300:
        return
    detail = {"status": status}
    if status in AMBIGUOUS_STATUS and not _safe(response):
        raise errors.indeterminate(f"http_{status}", f"provider answered {status}", detail=detail)
    if status in RETRYABLE_STATUS:
        raise errors.temporary(
            f"http_{status}", f"provider answered {status}", detail=detail, retry_after=_retry_after(response)
        )
    raise errors.permanent(f"http_{status}", f"provider answered {status}", detail=detail)


async def request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    errors: ErrorFamily = GENERIC,
    raise_for_status: bool = True,
    deadline: float = ATTEMPT_DEADLINE,
    **kw: Any,
) -> httpx.Response:
    """One attempt, bounded overall: httpx's read timeout is per read, so a trickled body could outlive it."""
    safe = method.upper() in SAFE_METHODS
    try:
        async with asyncio.timeout(deadline):
            response = await client.request(method, url, **kw)
    except SsrfBlocked:
        raise
    except TimeoutError as e:
        cls = errors.temporary if safe else errors.indeterminate
        raise cls("deadline_exceeded", f"no complete answer within {deadline:g}s") from e
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
        raise errors.temporary("connect_failed", type(e).__name__) from e
    except (httpx.WriteTimeout, httpx.WriteError) as e:
        raise errors.temporary("write_failed", type(e).__name__) from e
    except (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError) as e:
        cls = errors.temporary if safe else errors.indeterminate
        raise cls("response_lost", type(e).__name__) from e
    except httpx.HTTPError as e:
        raise errors.permanent("http_error", type(e).__name__) from e
    if raise_for_status:
        check_status(response, errors)
    return response


def json_body(response: httpx.Response, errors: ErrorFamily = GENERIC) -> Any:
    try:
        return response.json()
    except ValueError as e:
        raise errors.permanent("bad_provider_json", "provider response was not JSON") from e
