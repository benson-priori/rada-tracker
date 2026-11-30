import logging
from collections.abc import Awaitable
from dataclasses import dataclass
from functools import cache
from typing import TypeVar
from uuid import UUID

from fastapi import Depends, Request

from rada.api.security.budgets import Budgets, known_pool
from rada.api.security.client_sig import IP_HEADER, SIG_HEADER, SignatureRefused, canonical, signed_address
from rada.api.security.ratelimit import PRINCIPAL_DIMENSIONS, REQUEST_DIMENSIONS, RateLimiter
from rada.core.errors import Forbidden, NotFound, StepUpRequired
from rada.core.settings import Settings, client_ip_keys
from rada.identity import policy
from rada.identity.actor import Actor
from rada.identity.errors import Unauthenticated
from rada.identity.ports import Clock
from rada.identity.service import Identity

T = TypeVar("T")
log = logging.getLogger("rada.api.security")


@dataclass
class SecurityRuntime:
    identity: Identity
    limiter: RateLimiter
    budgets: Budgets
    settings: Settings
    clock: Clock


def runtime(request: Request) -> SecurityRuntime:
    rt = getattr(request.app.state, "security", None)
    if rt is None:
        raise RuntimeError("install_security(app, ...) was not called")
    return rt


def client_ip(request: Request, settings: Settings | None = None, clock: Clock | None = None) -> str:
    """The caller's address for rate limits and login events, most trusted first:
    - the address the web apps' server side signed (`X-Rada-Client-IP` under `X-Rada-Client-Sig`), when it verifies;
      an unsigned or refused one is never used, and each refusal reason is logged once;
    - `X-Real-IP` from a trusted local proxy; one that sends none is logged once, because every client behind it
      would otherwise share its address;
    - the peer."""
    settings = settings if settings is not None else runtime(request).settings
    signed = _signed(request, settings, clock)
    if signed is not None:
        return signed
    peer = request.client.host if request.client else "0.0.0.0"
    if peer in settings.api_trusted_proxies:
        forwarded = request.headers.get("x-real-ip", "").strip()
        try:
            return canonical(forwarded)
        except ValueError:
            _unforwarded(peer)
    return peer


def _signed(request: Request, settings: Settings, clock: Clock | None) -> str | None:
    address, signature = request.headers.get(IP_HEADER), request.headers.get(SIG_HEADER)
    if address is None and signature is None:
        return None
    try:
        keys = client_ip_keys(settings.api_client_ip_keys)
        if not keys:
            raise SignatureRefused("keys_unset")
        if address is None or signature is None:
            raise SignatureRefused("half_signed")
        now = (clock or runtime(request).clock).now().timestamp()
        return signed_address(address, signature, keys, now)
    except SignatureRefused as refused:
        _signature_refused(refused.reason)
        return None


@cache
def _unforwarded(peer: str) -> None:
    log.warning("client_ip_unforwarded peer=%s", peer)


@cache
def _signature_refused(reason: str) -> None:
    log.warning("client_ip_signature_refused reason=%s", reason)


def route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    return f"{request.method} {path}"


async def current_actor(request: Request) -> Actor:
    rt = runtime(request)
    cached = getattr(request.state, "actor", None)
    if cached is not None:
        return cached
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise Unauthenticated()
    actor = await rt.identity.actor_for(token.strip(), request.headers.get("x-rada-tenant"), route_template(request))
    if actor is None:
        raise Unauthenticated()
    request.state.actor = actor
    values = {"user": str(actor.user_id), "session": str(actor.session_id)}
    if actor.tenant_id is not None:
        values["tenant"] = str(actor.tenant_id)
    if actor.device_id is not None:
        values["device"] = str(actor.device_id)
    rate_class = getattr(request.state, "rate_class", "api")
    await rt.limiter.enforce(rate_class, values, dimensions=PRINCIPAL_DIMENSIONS)
    await rt.budgets.charge(actor, getattr(request.state, "budget_pool", None))
    return actor


def requires(permission: str):
    if permission not in policy.PERMISSIONS:
        raise ValueError(f"unknown permission: {permission}")

    async def dependency(actor: Actor = Depends(current_actor)) -> Actor:
        if not actor.can(permission):
            raise Forbidden(code="permission_denied")
        return actor

    dependency.__name__ = f"requires_{permission}"
    return dependency


async def requires_step_up(request: Request, actor: Actor = Depends(current_actor)) -> Actor:
    if not actor.is_stepped_up(runtime(request).clock.now()):
        raise StepUpRequired()
    return actor


async def requires_no_cooling(request: Request, actor: Actor = Depends(current_actor)) -> Actor:
    if actor.in_cooling(runtime(request).clock.now()):
        raise Forbidden(code="cooling_period")
    return actor


async def tenant_scope(actor: Actor = Depends(current_actor)) -> UUID:
    if actor.tenant_id is None:
        raise Forbidden(code="tenant_required")
    return actor.tenant_id


async def object_or_404[T](awaitable: Awaitable[T | None]) -> T:
    result = await awaitable
    if result is None:
        raise NotFound()
    return result


def rate_limited(class_name: str):
    RateLimiter.rules(class_name)

    async def dependency(request: Request) -> None:
        rt = runtime(request)
        request.state.rate_class = class_name
        await rt.limiter.enforce(class_name, {"ip": client_ip(request, rt.settings)}, dimensions=REQUEST_DIMENSIONS)

    dependency.__name__ = f"rate_limited_{class_name}"
    return dependency


def daily_pool(name: str):
    """Charges the route's reads to the named daily pool instead of the actor's own allowance. List it before any
    dependency that resolves `current_actor`, which charges on first use."""
    known_pool(name)

    async def dependency(request: Request) -> None:
        request.state.budget_pool = name

    dependency.__name__ = f"daily_pool_{name}"
    return dependency
