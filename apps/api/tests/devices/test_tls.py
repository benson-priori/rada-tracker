import asyncio
import datetime as dt
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from rada.core.settings import Settings
from rada.devices.listener import Limits, Listener
from rada.devices.memory_store import MemoryDeviceStore
from rada.devices.tls import (
    ACCEPTED,
    CERT_KEY,
    ESTABLISHED,
    KEY_KEY,
    PORT_KEY,
    TlsEndpoint,
    TlsMisconfigured,
    server_context,
    tls_endpoint,
)
from rada.ops.env_check import check_text
from rada.ops.metrics import ListenerCollector
from rada.ops.processes import tcp_check
from tests.devices.test_codec import CODEC8
from tests.devices.test_listener import IMEI, imei_packet

FIELDS = {PORT_KEY: "listener_tls_port", CERT_KEY: "listener_tls_cert_file", KEY_KEY: "listener_tls_key_file"}


def self_signed(name: str) -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return cert.public_bytes(serialization.Encoding.PEM), key_pem


@pytest.fixture
def pki(tmp_path):
    cert_pem, key_pem = self_signed("localhost")
    cert, key = tmp_path / "server.crt", tmp_path / "server.key"
    cert.write_bytes(cert_pem)
    key.write_bytes(key_pem)
    return cert, key, cert_pem, key_pem


def mismatched_key(tmp_path):
    _cert_pem, key_pem = self_signed("localhost")
    path = tmp_path / "other.key"
    path.write_bytes(key_pem)
    return path


def settings(**values):
    return Settings(_env_file=None, **values)


def tracker_listener(tls: TlsEndpoint | None = None) -> Listener:
    limits = Limits(poll_seconds=0.05, handshake_seconds=5.0)
    return Listener(MemoryDeviceStore(allowed={IMEI}), limits, "127.0.0.1", 0, tls=tls)


def tls_port(listener: Listener) -> int:
    return listener.tls_server.sockets[0].getsockname()[1]


def client_context(cert_pem: bytes, maximum: ssl.TLSVersion | None = None) -> ssl.SSLContext:
    context = ssl.create_default_context(cadata=cert_pem.decode())
    if maximum is not None:
        context.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        context.maximum_version = maximum
    return context


def test_the_tls_port_is_off_when_nothing_is_set():
    assert tls_endpoint(settings()) is None


def test_all_three_settings_give_the_endpoint(pki):
    cert, key, *_ = pki
    endpoint = tls_endpoint(settings(listener_tls_port=5028, listener_tls_cert_file=cert, listener_tls_key_file=key))
    assert endpoint == TlsEndpoint(5028, cert, key)


@pytest.mark.parametrize(
    "given",
    [[PORT_KEY], [CERT_KEY], [KEY_KEY], [PORT_KEY, CERT_KEY], [PORT_KEY, KEY_KEY], [CERT_KEY, KEY_KEY]],
)
def test_a_half_set_config_is_refused_naming_the_missing_key(given, pki):
    cert, key, *_ = pki
    values = {PORT_KEY: 5028, CERT_KEY: cert, KEY_KEY: key}
    with pytest.raises(TlsMisconfigured) as e:
        tls_endpoint(settings(**{FIELDS[k]: values[k] for k in given}))
    assert e.value.key == next(k for k in FIELDS if k not in given)
    assert "set all three or none" in e.value.problem


def test_the_tls_port_cannot_be_the_plain_port(pki):
    cert, key, *_ = pki
    with pytest.raises(TlsMisconfigured) as e:
        tls_endpoint(settings(listener_tls_port=5027, listener_tls_cert_file=cert, listener_tls_key_file=key))
    assert e.value.key == PORT_KEY


def test_a_missing_file_names_its_setting(pki, tmp_path):
    cert, key, *_ = pki
    with pytest.raises(TlsMisconfigured) as e:
        server_context(tmp_path / "absent.crt", key)
    assert e.value.key == CERT_KEY
    with pytest.raises(TlsMisconfigured) as e:
        server_context(cert, tmp_path / "absent.key")
    assert e.value.key == KEY_KEY


def test_a_key_that_does_not_match_the_certificate_is_refused_without_its_contents(pki, tmp_path):
    cert, *_ = pki
    other = mismatched_key(tmp_path)
    with pytest.raises(TlsMisconfigured) as e:
        server_context(cert, other)
    assert e.value.key == KEY_KEY
    assert "PRIVATE KEY" not in str(e.value) and str(other) not in str(e.value)


def test_the_context_is_tls12_or_newer_with_forward_secret_aead_ciphers_only(pki):
    cert, key, *_ = pki
    context = server_context(cert, key)
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2
    assert context.options & ssl.OP_NO_COMPRESSION
    tls12 = [c for c in context.get_ciphers() if c["protocol"] == "TLSv1.2"]
    assert tls12
    assert all(c["kea"] == "kx-ecdhe" and c["aead"] for c in tls12)


@pytest.fixture
async def tls_listener(pki):
    cert, key, cert_pem, _ = pki
    listener = await tracker_listener(TlsEndpoint(0, cert, key)).start()
    try:
        yield listener.store, listener, tls_port(listener), cert_pem
    finally:
        await listener.close()


async def test_without_tls_settings_only_the_plain_port_opens():
    listener = await tracker_listener().start()
    try:
        assert listener.tls_server is None and listener.is_serving()
    finally:
        await listener.close()


async def test_the_health_check_fails_when_the_tls_port_stops(tls_listener):
    _store, listener, _port, _ = tls_listener
    check = tcp_check(listener)
    assert await check()
    listener.tls_server.close()
    await listener.tls_server.wait_closed()
    assert listener.server.is_serving() and not await check()


async def test_a_bad_tls_key_stops_start_before_any_port_opens(pki, tmp_path):
    cert, *_ = pki
    listener = tracker_listener(TlsEndpoint(0, cert, mismatched_key(tmp_path)))
    with pytest.raises(TlsMisconfigured):
        await listener.start()
    assert listener.server is None and listener.tls_server is None


async def test_close_also_closes_the_tls_port(tls_listener):
    _store, listener, port, _ = tls_listener
    await listener.close()
    assert not listener.tls_server.is_serving() and not listener.server.is_serving()
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", port)


async def test_codec8_over_tls_is_acked_and_stored_by_the_same_listener(tls_listener):
    store, listener, port, cert_pem = tls_listener
    r, w = await asyncio.open_connection("127.0.0.1", port, ssl=client_context(cert_pem), server_hostname="localhost")
    try:
        assert w.get_extra_info("ssl_object").version() in ("TLSv1.2", "TLSv1.3")
        w.write(imei_packet(IMEI))
        assert await r.readexactly(1) == b"\x01"
        w.write(CODEC8)
        assert await r.readexactly(4) == b"\x00\x00\x00\x01"
        assert store.positions[-1][0] == IMEI
        assert listener.stats["records"] == 1
        assert listener.stats[ACCEPTED] == listener.stats[ESTABLISHED] == 1
    finally:
        w.close()


def exported_stats(listener: Listener) -> dict[str, float]:
    families = [m for m in ListenerCollector(listener).collect() if m.name == "rada_listener_stat"]
    return {s.labels["key"]: s.value for m in families for s in m.samples}


async def test_a_tls11_client_is_refused(tls_listener):
    _store, listener, port, cert_pem = tls_listener
    with pytest.raises((ssl.SSLError, ConnectionError)):
        _r, w = await asyncio.open_connection(
            "127.0.0.1", port, ssl=client_context(cert_pem, ssl.TLSVersion.TLSv1_1), server_hostname="localhost"
        )
        w.close()
    assert listener.stats[ACCEPTED] == 1 and listener.stats[ESTABLISHED] == 0


async def test_a_plain_client_on_the_tls_port_never_reaches_the_listener(tls_listener):
    store, listener, port, _ = tls_listener
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(imei_packet(IMEI) + CODEC8)
    try:
        assert await asyncio.wait_for(r.read(16), 5.0) == b""
    except ConnectionError:
        pass
    finally:
        w.close()
    assert store.positions == [] and listener.stats["records"] == 0
    exported = exported_stats(listener)
    assert exported[ACCEPTED] == 1 and exported.get(ESTABLISHED, 0) == 0


def test_the_env_check_refuses_a_half_set_tls_config():
    faults = check_text("RADA_LISTENER_TLS_PORT=5028\n")
    assert any(f.where == CERT_KEY and "set all three or none" in str(f) for f in faults)


def tls_env(cert, key) -> str:
    return f"{PORT_KEY}=5028\n{CERT_KEY}={cert.as_posix()}\n{KEY_KEY}={key.as_posix()}\n"


@pytest.mark.parametrize("broken", ["missing", "mismatched"])
def test_the_env_check_loads_the_tls_pair_and_names_only_the_setting(broken, pki, tmp_path):
    cert, *_ = pki
    key = tmp_path / "absent.key" if broken == "missing" else mismatched_key(tmp_path)
    faults = [f for f in check_text(tls_env(cert, key)) if f.where in FIELDS]
    assert [f.where for f in faults] == [KEY_KEY]
    assert tmp_path.name not in str(faults[0]) and "PRIVATE KEY" not in str(faults[0])


def test_the_env_check_accepts_a_loadable_tls_pair(pki):
    cert, key, *_ = pki
    assert not [f for f in check_text(tls_env(cert, key)) if f.where in FIELDS]


def test_the_env_check_accepts_no_tls_settings():
    assert not [f for f in check_text("") if f.where in FIELDS]
