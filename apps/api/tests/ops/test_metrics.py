from collections import Counter

import pytest

from rada.ops.metrics import STAT_NAMES, DbPoolCollector, ListenerCollector, Metrics


class FakeListener:
    def __init__(self):
        self.stats = Counter(records=7, duplicates=2, dropped_bad_packet=1, oddity=5)
        self.active = 3
        self.sessions = {"a": 1, "b": 2}
        self.per_ip = {"1.2.3.4": 2, "5.6.7.8": 1}


class FakePool:
    def get_size(self):
        return 4

    def get_idle_size(self):
        return 3

    def get_max_size(self):
        return 10


class FakeDb:
    pool = FakePool()


def samples(text: str) -> dict[str, float]:
    out = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            name, _, value = line.rpartition(" ")
            out[name] = float(value)
    return out


def test_listener_collector_maps_every_stat_key_and_keeps_unknown_ones():
    m = Metrics("listener", release="r1")
    m.registry.register(ListenerCollector(FakeListener()))
    s = samples(m.render().decode())
    assert s["rada_listener_connections_active"] == 3
    assert s["rada_listener_sessions"] == 2
    assert s["rada_listener_peers"] == 2
    assert s["rada_listener_records_total"] == 7
    assert s["rada_listener_duplicate_records_total"] == 2
    assert s["rada_listener_parse_errors_total"] == 1
    assert s["rada_listener_command_timeouts_total"] == 0, "known keys render even before the first event"
    assert s['rada_listener_stat_total{key="oddity"}'] == 5
    for name, _ in STAT_NAMES.values():
        assert name in s


def test_records_out_of_order_has_its_own_counter_so_an_alert_sees_the_first_ones():
    """Alert A18 watches this series. Under the catch-all it would be `rada_listener_stat_total{key=...}` and
    would only appear after the first event, so `increase()` would miss it; a named counter renders 0 first."""
    before = Metrics("listener", release="r1")
    before.registry.register(ListenerCollector(FakeListener()))
    assert samples(before.render().decode())["rada_listener_records_out_of_order_total"] == 0

    listener = FakeListener()
    listener.stats = {**listener.stats, "records_out_of_order": 4}
    after = Metrics("listener", release="r1")
    after.registry.register(ListenerCollector(listener))
    s = samples(after.render().decode())
    assert s["rada_listener_records_out_of_order_total"] == 4
    assert 'rada_listener_stat_total{key="records_out_of_order"}' not in s


def test_hooks_count_packets_and_observe_ack_latency():
    m = Metrics("listener")
    hooks = m.listener_hooks()
    hooks.on_packet("354002395635202", 3, 0.012)
    hooks.on_packet("354002395635202", 1, 0.3)
    s = samples(m.render().decode())
    assert s["rada_listener_packets_total"] == 2
    assert s["rada_listener_ack_seconds_count"] == 2
    assert s['rada_listener_ack_seconds_bucket{le="0.025"}'] == 1
    assert s['rada_listener_ack_seconds_bucket{le="0.5"}'] == 2


def test_time_job_records_ok_and_fail():
    m = Metrics("worker")
    with m.time_job("nightly"):
        pass
    with pytest.raises(RuntimeError), m.time_job("nightly"):
        raise RuntimeError("x")
    s = samples(m.render().decode())
    assert s['rada_job_runs_total{job="nightly",result="ok"}'] == 1
    assert s['rada_job_runs_total{job="nightly",result="fail"}'] == 1
    assert s['rada_job_seconds_count{job="nightly"}'] == 2


def test_pool_collector_and_build_info():
    m = Metrics("api", release="abc")
    m.registry.register(DbPoolCollector(FakeDb()))
    text = m.render().decode()
    s = samples(text)
    assert s['rada_db_pool_connections{state="open"}'] == 4
    assert s['rada_db_pool_connections{state="idle"}'] == 3
    assert s["rada_db_pool_max"] == 10
    assert 'rada_build_info{process="api",python="' in text and 'release="abc"} 1.0' in text


def test_registries_are_independent():
    a = Metrics("api")
    b = Metrics("worker")
    a.packets.inc()
    assert samples(a.render().decode())["rada_listener_packets_total"] == 1
    assert samples(b.render().decode())["rada_listener_packets_total"] == 0
    assert a.content_type.startswith("text/plain")
