import asyncio
import ssl
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from rada.core.settings import Settings
from rada.devices import codec

PORT_KEY = "RADA_LISTENER_TLS_PORT"
CERT_KEY = "RADA_LISTENER_TLS_CERT_FILE"
KEY_KEY = "RADA_LISTENER_TLS_KEY_FILE"
CIPHERS = "ECDHE+AESGCM:ECDHE+CHACHA20"
ACCEPTED = "tls_accepted"
ESTABLISHED = "tls_established"

Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


class TlsMisconfigured(ValueError):
    def __init__(self, key: str, problem: str):
        super().__init__(f"{key} {problem}")
        self.key = key
        self.problem = problem


@dataclass(frozen=True)
class TlsEndpoint:
    port: int
    cert_file: Path
    key_file: Path

    def context(self) -> ssl.SSLContext:
        return server_context(self.cert_file, self.key_file)


def tls_endpoint(s: Settings) -> TlsEndpoint | None:
    """The TLS tracker port when all three settings are given, None when none is; anything between is refused."""
    values = {PORT_KEY: s.listener_tls_port, CERT_KEY: s.listener_tls_cert_file, KEY_KEY: s.listener_tls_key_file}
    given = [key for key, value in values.items() if value is not None]
    if not given:
        return None
    missing = [key for key in values if key not in given]
    if missing:
        raise TlsMisconfigured(missing[0], f"is required when {' and '.join(given)} is set; set all three or none")
    if s.listener_tls_port == s.listener_port:
        raise TlsMisconfigured(PORT_KEY, "must differ from RADA_LISTENER_PORT")
    return TlsEndpoint(s.listener_tls_port, s.listener_tls_cert_file, s.listener_tls_key_file)


def server_context(cert_file: Path, key_file: Path) -> ssl.SSLContext:
    """TLS 1.2 or newer, forward-secret AEAD ciphers only. Errors name the setting, never the file's contents."""
    for key, path in ((CERT_KEY, cert_file), (KEY_KEY, key_file)):
        if not path.is_file():
            raise TlsMisconfigured(key, "is not a readable file")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers(CIPHERS)
    context.options |= ssl.OP_NO_COMPRESSION | ssl.OP_NO_RENEGOTIATION
    try:
        context.load_cert_chain(cert_file, key_file)
    except (ssl.SSLError, OSError) as e:
        raise TlsMisconfigured(KEY_KEY, "could not be loaded with the certificate; both must be PEM and match") from e
    return context


async def open_tls_port(
    handler: Handler, host: str, endpoint: TlsEndpoint, handshake_seconds: float, stats: Counter[str]
) -> asyncio.Server:
    """asyncio drops a failed handshake silently, so failures are `tls_accepted` minus `tls_established`."""
    loop = asyncio.get_running_loop()

    async def established(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        stats[ESTABLISHED] += 1
        await handler(reader, writer)

    def accepted() -> asyncio.StreamReaderProtocol:
        stats[ACCEPTED] += 1
        return asyncio.StreamReaderProtocol(asyncio.StreamReader(limit=codec.MAX_PACKET, loop=loop), established, loop)

    return await loop.create_server(
        accepted, host, endpoint.port, ssl=endpoint.context(), ssl_handshake_timeout=handshake_seconds
    )
