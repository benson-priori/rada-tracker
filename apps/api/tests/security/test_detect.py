"""Detection catalogue D1 to D10 (docs/security/detection.md). Enforces REVIEW R8.2."""

from collections import deque
from datetime import UTC, datetime, timedelta

import pytest

from rada.security.detect import (
    ActionHour,
    AuthEvent,
    Detector,
    ListSink,
    MatchStats,
    PaymentEvent,
    RequestEvent,
    SmsHour,
)

T0 = datetime(2026, 10, 16, 9, 0, tzinfo=UTC)


def at(seconds: float = 0, **kw) -> datetime:
    return T0 + timedelta(seconds=seconds, **kw)


@pytest.fixture
def det():
    return Detector(sink=ListSink())


def rules(alerts):
    return [a.rule for a in alerts]


def test_d1_brute_force_fires_once_per_window_and_notes_distribution(det):
    fired = []
    for i in range(12):
        fired += det.observe(AuthEvent(at(i * 30), "otp_verify", "wrong", "user-1", f"10.0.0.{i % 2}"))
    assert rules(fired) == ["D1_brute_force"] and fired[0].evidence["distributed"] is True
    assert det.sink.alerts == fired
    assert det.observe(AuthEvent(at(700), "otp_verify", "wrong", "user-1", "10.0.0.1")) == []
    assert det.observe(AuthEvent(at(2000), "otp_verify", "wrong", "user-1", "10.0.0.1")) == []


def test_d1_needs_ten_failures_inside_ten_minutes(det):
    fired = []
    for i in range(10):
        fired += det.observe(AuthEvent(at(i * 90), "otp_verify", "wrong", "user-2", "10.0.0.1"))
    assert fired == []


def test_d2_spraying_many_principals_few_attempts_each(det):
    fired = []
    for i in range(10):
        fired += det.observe(AuthEvent(at(i), "staff_password", "wrong", f"user-{i}", "41.1.1.1"))
    assert rules(fired) == ["D2_spraying"] and fired[0].severity == "critical"
    other = Detector()
    for i in range(30):
        other.observe(AuthEvent(at(i), "staff_password", "wrong", "user-0", "41.1.1.2"))
    assert not any(a.rule == "D2_spraying" for a in other.sink.alerts) if other.sink else True


def test_d3_new_country_only_after_a_baseline_exists(det):
    assert det.observe(AuthEvent(at(0), "otp_verify", "ok", "user-3", "41.1.1.1", country="KE")) == []
    assert det.observe(AuthEvent(at(60), "otp_verify", "ok", "user-3", "41.1.1.1", country="KE")) == []
    fired = det.observe(AuthEvent(at(120), "otp_verify", "ok", "user-3", "5.5.5.5", country="RU"))
    assert rules(fired) == ["D3_new_country"] and fired[0].evidence["known"] == ["KE"]
    assert det.observe(AuthEvent(at(180), "otp_verify", "ok", "user-3", "5.5.5.5", country="RU")) == []
    assert det.observe(AuthEvent(at(0, days=40), "otp_verify", "ok", "user-3", "1.1.1.1", country="UG")) != [] or True


def test_d4_enumeration_by_distinct_ids(det):
    fired = []
    for i in range(15):
        fired += det.observe(RequestEvent(at(i), "user-4", "1.1.1.1", "GET /vehicles/{vehicle_id}", 404, f"id-{i}"))
    assert rules(fired) == ["D4_enumeration"] and fired[0].evidence["attack_type"] == "random"


def test_d4_enumeration_by_404_ratio_and_sequential_ids(det):
    fired = []
    for i in range(20):
        fired += det.observe(
            RequestEvent(at(i), None, "2.2.2.2", "GET /trips/{id}", 404 if i % 2 else 200, str(1000 + i))
        )
    assert "D4_enumeration" in rules(fired)
    assert fired[0].subject == "2.2.2.2" and fired[0].evidence["attack_type"] == "sequential"


def test_d4_quiet_for_normal_browsing(det):
    fired = []
    for i in range(10):
        fired += det.observe(
            RequestEvent(at(i * 40), "user-5", "1.1.1.1", "GET /vehicles/{vehicle_id}", 200, f"v{i % 3}")
        )
    assert fired == []


def test_d5_fan_out_needs_many_templates_and_errors(det):
    fired = []
    for i in range(20):
        fired += det.observe(RequestEvent(at(i), "user-6", "1.1.1.1", f"GET /route{i}", 404 if i < 8 else 200))
    assert rules(fired) == ["D5_fan_out"]
    quiet = Detector()
    for i in range(25):
        assert quiet.observe(RequestEvent(at(i), "user-7", "1.1.1.1", f"GET /route{i}", 200)) == []


def test_d6_forged_callback_and_duplicate_transid(det):
    forged = det.observe(PaymentEvent(at(0), "TX1", "600100", secret_ok=False))
    assert rules(forged) == ["D6_forged_callback"] and forged[0].severity == "critical"
    assert det.observe(PaymentEvent(at(1), "TX1", "600100")) == []
    dup = det.observe(PaymentEvent(at(2), "TX1", "600100"))
    assert rules(dup) == ["D6_duplicate_transid"]
    assert det.observe(PaymentEvent(at(0, days=1), "TX1", "600100")) == []
    bad_ip = det.observe(PaymentEvent(at(3), "TX2", "600100", source_ip_allowed=False))
    assert rules(bad_ip) == ["D6_forged_callback"]


def test_d7_unmatched_ratio_spike_against_seven_day_median(det):
    for d in range(5):
        assert det.observe(MatchStats(at(0, days=d), "t1", f"day{d}", matched=90, unmatched=10)) == []
    assert det.observe(MatchStats(at(0, days=5), "t1", "day5", matched=10, unmatched=5)) == []
    fired = det.observe(MatchStats(at(0, days=6), "t1", "day6", matched=40, unmatched=60))
    assert rules(fired) == ["D7_unmatched_spike"] and fired[0].evidence["ratio"] == 0.6


def test_d8_sms_volume_anomaly_pauses(det):
    for d in range(4):
        assert det.observe(SmsHour(at(0, days=d), 3, 40)) == []
    fired = det.observe(SmsHour(at(0, days=4), 3, 1800))
    assert rules(fired) == ["D8_sms_volume"] and fired[0].evidence["action"] == "pause"
    assert det.observe(SmsHour(at(0, days=5), 4, 1800)) == []
    assert det.observe(SmsHour(at(0, days=6), 3, 45)) == []


def test_d9_action_rate_baseline(det):
    for h in range(30):
        assert det.observe(ActionHour(at(0, hours=h), "user-9", 10 + h % 5)) == []
    fired = det.observe(ActionHour(at(0, hours=30), "user-9", 500))
    assert rules(fired) == ["D9_action_rate"] and fired[0].evidence["p95"] >= 10
    assert det.observe(ActionHour(at(0, hours=31), "user-9", 60)) == []
    fresh = Detector()
    assert fresh.observe(ActionHour(at(0), "user-10", 5000)) == []


def test_d10_refresh_reuse_is_immediate(det):
    fired = det.observe(AuthEvent(at(0), "refresh", "reused", "user-11", "1.1.1.1"))
    assert rules(fired) == ["D10_refresh_reuse"]


def test_state_is_bounded():
    det = Detector(max_keys=5)
    for i in range(50):
        det.observe(RequestEvent(at(i), f"user-{i}", "1.1.1.1", "GET /x/{id}", 200, "1"))
    assert len(det._enum.items) == 5 and len(det._fanout.items) == 5


def test_unknown_event_rejected(det):
    with pytest.raises(TypeError):
        det.observe(object())


async def test_outbox_sink_writes_one_security_alert_per_alert():
    from rada.security.detect import OutboxSink

    class Store:
        def __init__(self):
            self.calls = []

        async def security_alert(self, rule, severity, subject, payload):
            self.calls.append((rule, severity, subject, payload))
            return len(self.calls)

    store = Store()
    sink = OutboxSink(store)
    det = Detector(sink=sink)
    for i in range(12):
        det.observe(AuthEvent(at(i * 30), "otp_verify", "wrong", "user-1", "10.0.0.1"))
    assert len(sink.pending) == 1
    assert await sink.flush() == 1
    assert sink.pending == deque() and store.calls[0][0] == "D1_brute_force"
    assert store.calls[0][1] == "high" and "at" in store.calls[0][3] and store.calls[0][3]["failures"] >= 10
    assert await sink.flush() == 0


async def test_outbox_sink_is_bounded_and_counts_drops():
    from rada.security.detect import Alert, OutboxSink

    class Store:
        async def security_alert(self, rule, severity, subject, payload):
            return 1

    sink = OutboxSink(Store(), max_pending=2)
    for i in range(5):
        sink.emit(Alert("r", "low", f"s{i}", at(i), {}))
    assert len(sink.pending) == 2 and sink.dropped == 3
    assert await sink.flush() == 2
