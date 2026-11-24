from collections.abc import Sequence

from fastapi import FastAPI, Request

from rada.api.security.budgets import Budgets, BudgetStore
from rada.api.security.deps import SecurityRuntime, client_ip, route_template
from rada.api.security.errors import install_error_handlers
from rada.api.security.headers import SecurityMiddleware, WiderBody
from rada.api.security.ratelimit import AlertSink, Escalator, RateLimiter, RateLimitStore
from rada.api.security.routers import account, audit, auth, sessions
from rada.core.settings import Settings
from rada.identity.ports import Clock
from rada.identity.service import Identity, SystemClock


def install_security(
    app: FastAPI,
    *,
    settings: Settings,
    identity: Identity,
    clock: Clock | None = None,
    rate_store: RateLimitStore | None = None,
    budget_store: BudgetStore | None = None,
    sink: AlertSink | None = None,
    wider_bodies: Sequence[WiderBody] = (),
) -> SecurityRuntime:
    """Every body is capped at `api_body_max_bytes` before routing, except a route in `wider_bodies`, which gets
    its own cap."""
    clock = clock or getattr(identity, "clock", None) or SystemClock()
    store = identity.store
    sink = sink or store
    limiter = RateLimiter(
        rate_store or store,
        Escalator(clock, settings.api_rate_limit_max_keys, sink),
        enabled=settings.api_rate_limit_enabled,
        sink=sink,
    )
    runtime = SecurityRuntime(
        identity=identity,
        limiter=limiter,
        budgets=Budgets(budget_store or store, settings, clock),
        settings=settings,
        clock=clock,
    )
    app.state.security = runtime
    app.router.redirect_slashes = False
    app.add_middleware(SecurityMiddleware, max_body_bytes=settings.api_body_max_bytes, wider=wider_bodies)
    install_error_handlers(app)

    @app.middleware("http")
    async def observe_outcomes(request: Request, call_next):
        response = await call_next(request)
        if response.status_code in (401, 403, 404, 429):
            actor = getattr(request.state, "actor", None)
            await limiter.observe(
                client_ip(request, settings, clock),
                str(actor.user_id) if actor else None,
                response.status_code,
                route_template(request),
            )
        return response

    app.include_router(auth.router)
    app.include_router(sessions.router)
    app.include_router(account.router)
    app.include_router(audit.router)
    return runtime
