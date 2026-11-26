"""Build deterministic, non-personal sample records for the four reference UIs."""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = json.loads((ROOT / "contracts/backend.snapshot.json").read_text())
NOW = "2026-10-27T07:42:00Z"


def uid(value):
    return f"00000000-0000-4000-8000-{value:012d}"


def default(node, source):
    if isinstance(node, ast.BinOp):
        return None if isinstance(node.right, ast.Constant) and node.right.value is None else default(node.left, source)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        primitives = {"str": "", "int": 0, "float": 0.0, "bool": False, "UUID": uid(1), "datetime": NOW, "date": "2026-10-27", "Any": {}, "dict": {}}
        return primitives[node.id] if node.id in primitives else default(ast.parse(SNAPSHOT["aliases"][source + ":" + node.id], mode="eval").body, source)
    if isinstance(node, ast.Subscript):
        if node.value.id in ("list", "Sequence", "tuple"):
            return []
        if node.value.id == "dict":
            return {}
        if node.value.id == "Literal":
            return default(node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else node.slice, source)
    raise ValueError(ast.unparse(node))


def model(source_path, class_name, **values):
    result = {key: default(ast.parse(annotation, mode="eval").body, source_path) for key, annotation in SNAPSHOT["models"][source_path + ":" + class_name].items()}
    result.update(values)
    return result


fleet, trip, pay = "rada/fleet/models.py", "rada/trips/models.py", "rada/payments/models.py"
alerts, reports, install = "rada/alerts/models.py", "rada/reports/models.py", "rada/install/models.py"
billing, devices = "rada/billing/models.py", "rada/devices/admin.py"
plates = ["KDA 482Q", "KDB 217R", "KDC 903L", "KDL 455V"]
data = {}
data["vehicles"] = [model(fleet, "Vehicle", id=uid(10+i), tenant_id=uid(1), plate=plate, model=["Isuzu NQR 81", "Mitsubishi FH", "Isuzu NQR 71", "Toyota Coaster"][i], seats=33, status="active", current_imei=str(352093089634510+i), payment_target_kind="till", payment_target_ref=str(524001+i)) for i, plate in enumerate(plates)]
data["positions"] = [model(fleet, "VehiclePosition", vehicle_id=uid(10+i), plate=plate, imei=str(352093089634510+i), time=NOW, received_at=NOW, lat=-1.286+i*.013, lon=36.817-i*.025, speed=[42, 0, 26, 0][i], ignition=1, online=i != 3, stale=i == 3, moving=i in (0, 2), quarantined=False, zone_name=["Kawangware", "Westlands", "CBD", "Kikuyu"][i]) for i, plate in enumerate(plates)]
data["telemetry"] = data["positions"]
data["trips"] = [model(trip, "Trip", id=uid(100+i), tenant_id=uid(1), vehicle_id=uid(10+i%4), plate=plates[i%4], status="closed", started_at=f"2026-10-27T{4+i//4:02d}:{(i%4)*12:02d}:00Z", ended_at=f"2026-10-27T{5+i//4:02d}:{(i%4)*12:02d}:00Z", start_zone="Kawangware", end_zone="CBD", distance_m=18600+i*210, duration_s=2400, max_speed=62, route_key="kawangware-cbd", engine_version=1, expected_cents=380000, taken_cents=0 if i == 2 else 348000+i*1300) for i in range(12)]
data["alerts"] = [model(alerts, "Alert", id=uid(200+i), tenant_id=uid(1), vehicle_id=uid(10+i), plate=plates[i], kind=kind, severity=severity, title=title, body=body, status="open", occurrences=1, raised_at=NOW, last_seen_at=NOW) for i, (kind, severity, title, body) in enumerate([
    ("no_payment", "critical", "A trip with no M-Pesa collected", "Review the completed trip and confirm any cash collected."),
    ("power_lost", "warning", "External power disconnected", "Check the tracker installation on this vehicle."),
    ("tracker_offline", "warning", "Tracker has not reported", "The last known position may be out of date."),
])]
data["hesabu"] = [model(pay, "Hesabu", vehicle_id=uid(10+i), plate=plate, trips=6+i, expected_cents=1800000+i*100000, mpesa_cents=1650000+i*90000, cash_cents=100000, variance_cents=-50000-i*10000) for i, plate in enumerate(plates)]
data["reports"] = [model(reports, "FleetDay", day=f"2026-10-{21+i:02d}", vehicles=4, trips=22+i, km_m=290000+i*11000, km_source="gps", expected_cents=6000000+i*90000, taken_cents=5500000+i*120000, cash_cents=300000, cents_per_km=18000) for i in range(7)]
data["zones"] = [model(fleet, "Zone", id=uid(300+i), zone_set_id=uid(350), name=name, lat=-1.286+i*.01, lon=36.817-i*.02, radius_m=250, main=i == 0) for i, name in enumerate(["CBD", "Kawangware", "Westlands"])]
data["jobs"] = [model(install, "Job", id=uid(400+i), tenant_id=uid(1), request_id=uid(420+i), vehicle_id=uid(10+i), plate=plates[i], technician_id=uid(900), status="scheduled" if i == 0 else "checks_running", imei=None if i == 0 else "352093089634511", scheduled_for=NOW) for i in range(2)]
data["jobChecks"] = [model(install, "JobCheck", id=uid(440+i), job_id=uid(400), kind=kind, result="pending", value=None, at=NOW, by_user=None) for i, kind in enumerate(["power", "ignition", "gps", "sim"])]
data["jobChecks"] += [dict(check, id=uid(460+i), job_id=uid(401)) for i, check in enumerate(data["jobChecks"])]
data["jobStatus"] = [model(install, "JobDeviceStatus", imei="352093089634510", online=True, last_seen=NOW, time=NOW, received_at=NOW, lat=-1.28, lon=36.81, sats=12, ignition=0, voltage_mv=12600, quarantined=False, at=NOW)]
data["installRequests"] = [model(install, "InstallRequest", id=uid(420+i), tenant_id=uid(1), vehicle_id=uid(10+i), plate=plates[i], notes="Kawangware terminus, call before arrival", status="scheduled", job_id=uid(400+i)) for i in range(2)]
data["technicians"] = [model(install, "Technician", user_id=uid(900+i), name=name, phone="+2547•••••678", role="in_house", employer="Rada", fleets_allowed=None, has_device=True, active=True) for i, name in enumerate(["Joseph Otieno", "Grace Mutua"])]
data["packages"] = [model(billing, "Package", code=code, name=name, rank=i, sort_order=i, active=True, price_cents=price, period_days=30, due_days=7, terms_from=NOW, features=features, version=1) for i, (code, name, price, features) in enumerate([
    ("track", "Track", 90000, ["Live positions", "Automatic trips"]),
    ("plus", "Plus", 130000, ["Live positions", "Automatic trips", "Alerts"]),
    ("assurance", "Assurance", 190000, ["Live positions", "Automatic trips", "M-Pesa per trip", "Hesabu", "Reports"]),
])]
data["devices"] = [model(devices, "Device", imei=str(352093089634510+i), model="FMB150", status=("online" if i != 3 else "offline") if i < 4 else "stock", tenant_id=uid(1) if i < 4 else None, plate=plates[i] if i < 4 else None, online=i != 3, quarantined=False, last_seen=NOW, firmware="03.27.10", profile="PSV standard v4") for i in range(6)]
data["customers"] = [{"id": uid(1+i), "name": name, "contact_name": contact, "phone_masked": "+2547•••••678", "package_code": "assurance", "vehicle_count": count, "status": status, "created_at": NOW, "version": 1} for i, (name, contact, count, status) in enumerate([("Kawangware Line Partners", "James Kamau", 4, "active"), ("City Shuttle SACCO", "Mary Njeri", 12, "trial"), ("Kikuyu Express", "Peter Mwangi", 8, "overdue")])]
data["members"] = [{"user_id": uid(600+i), "name": name, "phone_masked": "+2547•••••678", "role": role, "status": "active", "vehicle_scope": None, "version": 1} for i, (name, role) in enumerate([("James Kamau", "owner"), ("Mary Njeri", "manager"), ("Peter Mwangi", "viewer")])]
data["staff"] = [dict(member, role=["super", "ops", "finance"][i]) for i, member in enumerate(data["members"])]
data["sessions"] = [{"session_id": uid(800+i), "kind": "web", "device_id": None, "device_name": None, "created_at": NOW, "last_seen": NOW, "trusted_until": None, "user_agent": ["This browser", "Chrome on Windows"][i], "current": i == 0} for i in range(2)]
data["unmatched"] = [model(pay, "Payment", id=uid(700), tenant_id=uid(1), trans_id="TJR4RX2P1A", source="daraja_c2b", amount_cents=120000, trans_time=NOW, operating_day="2026-10-27", payer_masked="J*** K***", state="unmatched", reason="reference_not_found")]
data["audit"] = [{"id": str(i), "at": NOW, "actor_label": actor, "action": action, "subject": subject, "request_id": "demo-reference"} for i, (actor, action, subject) in enumerate([("James Kamau", "cash_handin.set", "KDA 482Q"), ("Mary Njeri", "alert.acknowledge", "KDB 217R"), ("Rada system", "trip.closed", "KDC 903L")])]
owner = {"user_id": uid(600), "kind": "owner_user", "role": "owner", "tenant_id": uid(1), "memberships": [{"tenant_id": uid(1), "role": "owner", "vehicle_scope": None}], "permissions": ["fleet_view", "payments_view", "devices_view", "export", "alerts_manage", "vehicles_edit", "zones_edit", "cash_record", "payments_assign", "team_manage", "billing_manage", "support_grant", "audit_view"], "stepped_up_until": None, "cooling_until": None, "device_id": None}
office = dict(owner, kind="staff", role="super", tenant_id=None, memberships=[], permissions=["overview", "customers_view", "customers_edit", "packages_view", "packages_edit", "inventory_view", "inventory_edit", "technicians_view", "technicians_edit", "staff_manage", "audit_view_all"])
technician = dict(owner, user_id=uid(900), kind="technician", role="in_house", tenant_id=None, memberships=[], permissions=["jobs_mine", "jobs_execute"])
cash = model(pay, "CashHandin", id=uid(750), tenant_id=uid(1), vehicle_id=uid(10), plate=plates[0], operating_day="2026-10-27", amount_cents=0, version=0)
# The served HTTP projections intentionally omit domain-only fields.
data["customers"] = [{"id": row["id"], "name": row["name"], "kind": "group", "owner_user_id": owner["user_id"], "status": "suspended" if row["status"] == "overdue" else "active", "created_at": NOW} for row in data["customers"]]
data["members"] = [{"user_id": row["user_id"], "name": row["name"], "phone": "+254712345678", "role": row["role"], "vehicle_scope": row["vehicle_scope"], "since": NOW} for row in data["members"]]
data["staff"] = [{"id": row["user_id"], "name": row["name"], "phone": None, "email": f"staff{i}@example.invalid", "kind": "staff", "role": row["role"], "status": "active", "has_password": True, "has_totp": False, "cooling_until": None, "created_at": NOW} for i, row in enumerate(data["staff"])]
data["technicianUsers"] = [{"id": technician["user_id"], "name": "John Otieno", "phone": "+254712345678", "email": "john.otieno@example.invalid", "kind": "technician", "role": None, "status": "active", "has_password": False, "has_totp": False, "cooling_until": None, "created_at": NOW}]
for row in data["devices"]:
    row["sim_matches"] = None if row["attested_iccid"] is None else row["sim_iccid"] == row["attested_iccid"]
data["invites"] = [{"id": uid(950), "phone": "+254700123456", "role": "viewer", "vehicle_scope": [data["vehicles"][0]["plate"]], "invited_by": owner["user_id"], "expires_at": "2026-11-01T09:00:00Z", "created_at": NOW}]
data["rejectedDevices"] = [{"imei": "352093089634511", "peer": "192.0.2.10", "attempts": 3, "first_seen": NOW, "last_seen": NOW}]
data["deviceCommands"] = [{"id": 1, "imei": data["devices"][0]["imei"], "command": "getinfo", "status": "answered", "source": "staff", "created_at": NOW, "sent_at": NOW, "answered_at": NOW, "response": "Device responded"}]
data["vehicleDays"] = [{"vehicle_id": row["id"], "plate": row["plate"], "day": data["reports"][-1]["day"], "trips": 6, "km_m": 82000, "km_source": "gps", "expected_cents": 150000, "taken_cents": 140000, "cash_cents": 10000, "cents_per_km": 1707} for row in data["vehicles"]]

target = ROOT / "packages/demo-data/src/fixtures.json"
target.write_text(json.dumps({"actors": {"owner": owner, "office": office, "technician": technician}, "data": data, "cashHandin": cash}, indent=2) + "\n")
print("Created deterministic development fixtures.")
