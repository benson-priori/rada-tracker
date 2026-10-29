import json
import uuid

from rada.api.security.errors import PayloadTooLarge

SECURITY_HEADERS = {
    b"cache-control": b"no-store",
    b"x-content-type-options": b"nosniff",
    b"x-frame-options": b"DENY",
    b"referrer-policy": b"no-referrer",
    b"content-security-policy": b"default-src 'none'; frame-ancestors 'none'",
    b"permissions-policy": b"geolocation=(), camera=(), microphone=()",
}
STRIP_HEADERS = {b"server", b"x-powered-by"}


class SecurityMiddleware:
    def __init__(self, app, max_body_bytes: int = 262144):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                if int(declared) > self.max_body_bytes:
                    await self._reject(send, request_id)
                    return
            except ValueError:
                await self._reject(send, request_id, status=400, code="invalid")
                return
        received = 0

        async def guarded_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    raise PayloadTooLarge()
            return message

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                raw = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() not in STRIP_HEADERS and k.lower() not in SECURITY_HEADERS
                ]
                raw.extend(SECURITY_HEADERS.items())
                raw.append((b"x-request-id", request_id.encode()))
                message["headers"] = raw
            await send(message)

        await self.app(scope, guarded_receive, guarded_send)

    @staticmethod
    async def _reject(send, request_id: str, status: int = 413, code: str = "payload_too_large") -> None:
        body = json.dumps({"error": {"code": code, "status": status, "request_id": request_id}}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"x-request-id", request_id.encode()),
            *list(SECURITY_HEADERS.items()),
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
