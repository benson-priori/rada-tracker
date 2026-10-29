import inspect
import logging
from collections.abc import Callable, Mapping
from typing import Any

from fastapi import Request

from rada.adapters.errors import RequestMeta
from rada.api.security.deps import client_ip, runtime
from rada.core.errors import NotFound
from rada.identity.tokens import equal

log = logging.getLogger("rada.api.security.webhooks")

# A provider adapter judges provider evidence (source ip, signature). It never needs the caller's credentials,
# and anything handed to it can end up in its logs, so these never leave the API.
PRIVATE_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "cookie", "set-cookie", "x-device-secret", "x-api-key"}
)


def public_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in PRIVATE_HEADERS}


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def webhook_guard(
    name: str, secret_for: Callable[[str], Any], verify_origin: Callable[[Any], Any], *, key_param: str | None = None
):
    """Guard a provider webhook. The guard owns the path secret: it is the only place the secret is compared,
    and the adapter's `verify_origin` judges provider evidence only (source ip, signature).

    A wrong secret and a rejected origin answer the same 404, so a caller holding a leaked secret cannot tell
    that it is the right one. The reason stays in the log.
    """

    async def dependency(request: Request) -> None:
        rt = runtime(request)
        ip = client_ip(request, rt.settings)
        presented = request.path_params.get("secret", "")
        key = request.path_params.get(key_param, name) if key_param else name
        expected = await _maybe_await(secret_for(key))
        if not presented or not expected or not equal(str(expected), str(presented)):
            await _reject(rt, name, key, ip, "secret")
        meta = RequestMeta(client_ip=ip, path_secret=str(presented), headers=public_headers(request.headers))
        if not await _maybe_await(verify_origin(meta)):
            await _reject(rt, name, key, ip, "origin")

    dependency.__name__ = f"webhook_guard_{name}"
    return dependency


async def _reject(rt: Any, name: str, key: str, ip: str, reason: str) -> None:
    log.warning("webhook_reject name=%s key=%s ip=%s reason=%s", name, key, ip, reason)
    await rt.limiter.observe(ip, None, 404, f"webhook:{name}")
    raise NotFound()
