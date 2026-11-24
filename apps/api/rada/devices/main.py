from rada.core.db import Db
from rada.core.settings import Settings
from rada.devices.listener import Limits, Listener, PacketHooks
from rada.devices.pg_store import PgDeviceStore
from rada.devices.tls import tls_endpoint


def limits_from(s: Settings) -> Limits:
    return Limits(
        max_conn=s.listener_max_conn,
        max_conn_per_ip=s.listener_max_conn_per_ip,
        handshake_seconds=s.listener_handshake_seconds,
        idle_seconds=s.listener_idle_seconds,
        command_timeout=s.listener_command_timeout,
        command_ttl_hours=s.listener_command_ttl_hours,
        probe_sim=True,
    )


async def open_listener(s: Settings, hooks: PacketHooks | None = None) -> tuple[Listener, Db]:
    tls = tls_endpoint(s)
    db = await Db.connect(
        s.db_listener_dsn,
        min_size=2,
        max_size=8,
        statement_timeout_ms=s.db_listener_statement_timeout_ms,
        acquire_timeout_s=2.0,
    )
    try:
        listener = Listener(PgDeviceStore(db), limits_from(s), s.listener_host, s.listener_port, hooks=hooks, tls=tls)
        await listener.start()
    except BaseException:
        await db.close()
        raise
    return listener, db
