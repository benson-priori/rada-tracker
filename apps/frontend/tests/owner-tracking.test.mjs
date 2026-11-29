import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

const load = (source) =>
  import(
    pathToFileURL(path.join(process.env.RADA_MODULE_BUILD, source.replace(/\.ts$/, ".mjs"))).href
  );
const contracts = await load("packages/contracts/src/index.ts");
const fleet = await load("features/fleet/src/index.ts");
const trips = await load("features/trips/src/index.ts");
const { fitRegion } = await load("packages/ui-native/src/map-region.ts");
const routes = await load("apps/mobile/owner/src/map/routes.ts");
const layers = await load("apps/mobile/owner/src/map/layers.ts");
const { statusColors } = await load("packages/design-tokens/src/index.ts");
const alerts = await load("features/alerts/src/index.ts");
const { fleetEmptyText } = await load("apps/mobile/owner/src/fleet/empty.ts");
const { emptyNote, NOT_LOADED_TEXT } = await load("apps/mobile/owner/src/map/empty-note.ts");
const copy = await load("apps/mobile/owner/src/alerts/copy.ts");
const flags = await load("apps/mobile/owner/src/vehicle/flags.ts");

const examples = contracts.ownerTrackExamples;
const status = contracts.FleetStatusSchema.parse(examples.fleetStatus);
const summary = contracts.DaySummarySchema.parse(examples.daySummary);
const track = contracts.TripTrackSchema.parse(examples.tripTrack);
const [stopped, offline, unshared] = status.items;
const alertVectors = JSON.parse(
  fs.readFileSync(
    path.join(process.env.RADA_SOURCE_ROOT, "packages/contracts/vectors/owner-alerts.json"),
    "utf8",
  ),
);
const [idleAlert, silentAlert] = contracts.AlertsOutSchema.parse(
  alertVectors["GET /alerts?status=open"],
).items;

function recorder(answers) {
  const calls = [];

  return {
    calls,
    async request(path, decoder, request = {}) {
      calls.push({ path, request });

      return decoder.parse(answers[path]);
    },
  };
}

test("each Home status count opens Fleet already filtered to that status", () => {
  for (const kind of fleet.FLEET_STATUSES) {
    const target = routes.fleetTarget(kind);
    assert.deepEqual(target, { screen: "Fleet", params: { status: kind } });
    const filter = fleet.parseFleetFilter(target.params.status);
    assert.equal(filter, kind);
    const view = fleet.fleetView(status.items, filter, "");
    assert.ok(view.rows.every((row) => row.status === kind));
    assert.equal(view.rows.length, status.counts[kind]);
    assert.equal(view.counts[kind], status.counts[kind]);
  }
  assert.deepEqual(routes.fleetTarget("all"), { screen: "Fleet", params: undefined });
  assert.equal(fleet.parseFleetFilter(routes.fleetTarget("all").params?.status), "all");
  assert.equal(fleet.parseFleetFilter(undefined), "all");
  assert.equal(fleet.parseFleetFilter("parked"), "all");
  assert.equal(fleet.fleetView(status.items, "all", "").rows.length, status.items.length);
});

test("the plate search ignores spaces and case, and every chip count follows it", () => {
  assert.ok(fleet.matchesPlate("KAA 001A", "kaa001"));
  assert.ok(fleet.matchesPlate("KAA 001A", " 001 a "));
  assert.ok(!fleet.matchesPlate("KAA 001A", "002"));
  const view = fleet.fleetView(status.items, "all", "002");
  assert.deepEqual(
    view.rows.map((row) => row.plate),
    ["KAA 002B"],
  );
  assert.deepEqual(view.counts, { all: 1, stopped: 0, live: 0, offline: 1, unknown: 0 });
});

test("a vehicle without a position goes under Not on the map and is never pinned", () => {
  const { onMap, offMap } = fleet.splitByMap(status.items);
  assert.deepEqual(
    onMap.map((item) => item.vehicle_id),
    [stopped.vehicle_id, offline.vehicle_id],
  );
  assert.deepEqual(offMap, [unshared]);
  const pins = layers.vehiclePins(status.items);
  assert.ok(!pins.some((pin) => pin.key === unshared.vehicle_id));
  assert.deepEqual(
    pins.map((pin) => [pin.lat, pin.lon, pin.color]),
    [
      [stopped.position.lat, stopped.position.lon, statusColors.stopped],
      [offline.position.lat, offline.position.lon, statusColors.offline],
    ],
  );
  assert.equal(fleet.offMapLine(offMap), "Not on the map: KAA 003C (status not shared).");
  assert.equal(fleet.offMapLine([]), null);
  assert.equal(fitRegion([]), null);
  assert.equal(fitRegion([{ lat: Number.NaN, lon: 36.8 }]), null);
});

test("a pin opens its vehicle, and the map fits every real point with a margin", () => {
  const opened = [];
  const [pin] = layers.vehiclePins(status.items, (vehicleId) => opened.push(vehicleId));
  pin.onPress();
  assert.deepEqual(opened, [stopped.vehicle_id]);
  assert.match(pin.description, /^Stopped at Example terminus · since \d{2}:\d{2}$/);
  const region = fitRegion([
    { lat: -1.3, lon: 36.8 },
    { lat: -1.2, lon: 36.9 },
  ]);
  assert.ok(Math.abs(region.latitude + 1.25) < 1e-9);
  assert.ok(Math.abs(region.longitude - 36.85) < 1e-9);
  assert.ok(region.latitudeDelta > 0.1 && region.longitudeDelta > 0.1);
  assert.equal(fitRegion([{ lat: -1.3, lon: 36.8 }]).latitudeDelta, 0.01);
});

test("a failed read is never worded as an empty list", () => {
  const words = {
    loading: "Loading vehicles…",
    missing: "Vehicle status is not available yet.",
    empty: fleetEmptyText("all", "", 0),
  };
  const read = (state) => ({ loading: false, missing: false, error: null, ...state });
  assert.equal(emptyNote(read({ loading: true }), words), words.loading);
  assert.equal(emptyNote(read({ missing: true }), words), words.missing);
  assert.equal(emptyNote(read(), words), "No vehicles in your fleet yet.");
  for (const error of [new Error("503"), { status: 503 }, "unavailable", undefined]) {
    const note = emptyNote(read({ error }), words);
    assert.equal(note, NOT_LOADED_TEXT);
    assert.ok(!/no vehicles/i.test(note));
  }
  assert.equal(emptyNote(read({ missing: true }), { loading: "L", empty: "E" }), "E");
});

test("statuses read in the owner's words, with unknown as Status not shared", () => {
  assert.equal(fleet.whereLine(stopped), "Stopped at Example terminus");
  assert.equal(fleet.whereLine({ status: "stopped", place_name: null }), "Stopped");
  assert.equal(fleet.whereLine(offline), "No signal");
  assert.equal(fleet.whereLine(unshared), "Status not shared");
  assert.equal(fleet.whereLine({ status: "live", place_name: "Town" }), "Reporting");
  assert.equal(fleet.unknownReason(unshared), "Its tracker has not reported yet.");
  assert.equal(fleet.unknownReason(stopped), null);
  assert.deepEqual(fleet.FLEET_FILTERS.map(fleet.filterLabel), [
    "All",
    "Stopped",
    "Reporting",
    "No signal",
    "Not shared",
  ]);
});

test("empty lists and missing figures say so instead of showing a zero", () => {
  assert.equal(fleetEmptyText("all", "", 0), "No vehicles in your fleet yet.");
  assert.equal(fleetEmptyText("all", " KZZ ", 3), "No vehicles match “KZZ”.");
  assert.equal(fleetEmptyText("offline", "", 3), "No vehicles show “No signal” right now.");
  assert.equal(copy.alertsTitle(0), "All caught up");
  assert.equal(copy.alertsTitle(2), "2 new");
  assert.equal(
    copy.alertsEmptyText({ idle_at_terminus: false, tracker_silent: false }),
    "No alerts. Turn alert types on in Account.",
  );
  assert.equal(
    copy.alertsEmptyText({ idle_at_terminus: false, tracker_silent: true }),
    "No alerts right now.",
  );
  assert.equal(
    copy.alertsEmptyText({ idle_at_terminus: true, tracker_silent: true }),
    "No alerts right now.",
  );
  assert.equal(copy.alertsEmptyText(null), "No alerts right now.");
  const idleDay = summary.vehicles.find((vehicle) => vehicle.trips_done === 0);
  const lines = trips.dayLines(idleDay);
  assert.equal(lines.averageTrip, "No trip data yet");
  assert.equal(lines.mpesa, "M-Pesa not linked");
  assert.equal(lines.perTrip, "Not linked");
  assert.equal(trips.mpesaLine({ state: "hidden" }), null);
  assert.equal(trips.perTripLine({ state: "hidden" }), null);
  assert.equal(
    trips.perTripLine({ state: "received", received_cents: 0, per_trip_cents: null }),
    "No trip data yet",
  );
  const empty = trips.trackView({ ...track, points: [], start: null, end: null });
  assert.equal(empty.note, "No trip data yet");
  assert.deepEqual(empty.line, []);
});

test("today's figures come from the day summary as they are", () => {
  const lines = trips.dayLines(summary.fleet);
  assert.equal(lines.trips, "6");
  assert.equal(lines.tripKm, "84.2");
  assert.equal(lines.averageTrip, "49 min");
  assert.match(lines.mpesa, /12,400/);
  assert.match(lines.perTrip, /3,100/);
  const view = trips.trackView(track);
  assert.equal(view.completeness, "Partial");
  assert.equal(view.note, null);
  assert.equal(view.line.length, track.points.length);
  assert.deepEqual(view.start, track.start);
});

test("an alert about a bus opens that bus, in the app and from a tapped notification", async () => {
  const vehicleId = stopped.vehicle_id;
  assert.deepEqual(routes.alertTarget({ vehicle_id: vehicleId }), {
    screen: "Vehicle",
    params: { vehicleId },
  });
  assert.equal(routes.alertTarget({ vehicle_id: null }), null);
  const pushed = alertVectors["GET /alerts/{alert_id}"];
  const http = recorder({ [`/alerts/${pushed.id}`]: pushed });
  const alert = await alerts.createAlertsGateway(http).get(pushed.id);
  assert.equal(http.calls[0].path, `/alerts/${pushed.id}`);
  assert.deepEqual(routes.alertTarget(alert), routes.vehicleTarget(pushed.vehicle_id));
  assert.throws(() => alerts.createAlertsGateway(http).get("../me/alert-preferences"));
  assert.equal(http.calls.length, 1);
  assert.deepEqual(routes.tripTarget({ id: track.trip_id, vehicle_id: vehicleId }), {
    screen: "Trip",
    params: { tripId: track.trip_id, vehicleId },
  });
});

test("the idle flag follows the server's open idle alert for that bus only", async () => {
  const idle = { ...idleAlert, vehicle_id: stopped.vehicle_id };
  assert.match(
    flags.idleFlag(stopped, [idle]),
    /^Idle longer than usual\. No trip recorded since \d{2}:\d{2}\.$/,
  );
  assert.match(flags.idleFlag(stopped, [idle]), /11:24/);
  assert.equal(flags.idleFlag(stopped, [{ ...idle, status: "resolved" }]), null);
  assert.equal(flags.idleFlag(stopped, [{ ...idle, vehicle_id: offline.vehicle_id }]), null);
  assert.equal(flags.idleFlag(stopped, [{ ...idle, kind: "tracker_silent" }]), null);
  assert.equal(flags.idleFlag(stopped, []), null);
  const http = recorder({ "/alerts": { items: [idle], next_cursor: null } });
  await alerts
    .createAlertsGateway(http)
    .list({ limit: 1 }, undefined, flags.idleQuery(stopped.vehicle_id));
  assert.deepEqual(http.calls[0].request.query, {
    limit: 1,
    status: "open",
    kind: "idle_at_terminus",
    vehicle: stopped.vehicle_id,
  });
});

test("alert rows read from kind, plate, place and since, not from the title", () => {
  assert.deepEqual(alerts.alertLine(idleAlert), {
    title: "KAA 001A idle at Stage A",
    text: "No trip since 11:24",
  });
  assert.equal(
    alerts.alertLine({ ...idleAlert, place: null }).title,
    "KAA 001A idle at a terminus",
  );
  const silent = alerts.alertLine(silentAlert);
  assert.equal(silent.title, "KAA 002B not reporting");
  assert.match(silent.text, /^Last report 10:02\. Check or relink the tracker$/);
  assert.deepEqual(
    alerts.alertLine({
      ...idleAlert,
      kind: "payment_gap",
      title: "Server title",
      body: "Server body",
    }),
    { title: "Server title", text: "Server body" },
  );
});

test("an alert switch saves the whole set, and only the caller's own", async () => {
  const preferences = contracts.AlertPreferencesOutSchema.parse(
    alertVectors["GET /me/alert-preferences"],
  );
  const next = alerts.withSwitch(preferences, "tracker_silent", false);
  assert.deepEqual(next, { ...preferences, tracker_silent: false });
  assert.deepEqual(
    alerts.ALERT_SWITCHES.map((item) => item.key),
    ["idle_at_terminus", "tracker_silent"],
  );
  assert.equal(alerts.allSwitchedOff(null), false);
  assert.equal(alerts.allSwitchedOff({ idle_at_terminus: false, tracker_silent: false }), true);
  const http = recorder({ "/me/alert-preferences": next });
  const store = alerts.createAlertPreferences(http);
  assert.deepEqual(await store.set(next), next);
  assert.deepEqual(http.calls[0], {
    path: "/me/alert-preferences",
    request: { method: "PUT", body: next },
  });
  assert.throws(() => store.set({ idle_at_terminus: true }));
  assert.throws(() => store.set({ ...next, user_id: stopped.vehicle_id }));
  assert.equal(http.calls.length, 1);
});

test("the tracking reads ask L1's routes with the day and vehicle they need", async () => {
  const vehicleId = stopped.vehicle_id;
  const http = recorder({
    "/live/status": examples.fleetStatus,
    "/live/layers": examples.mapLayers,
    [`/trips/${track.trip_id}/track`]: examples.tripTrack,
    "/reports/day-summary": examples.daySummary,
  });
  const live = fleet.createLiveFleetGateway(http);
  const tripReads = trips.createTripsGateway(http);
  await live.status();
  await live.layers();
  await tripReads.track(track.trip_id);
  await tripReads.daySummary("2026-11-24", vehicleId);
  assert.deepEqual(
    http.calls.map((call) => call.path),
    ["/live/status", "/live/layers", `/trips/${track.trip_id}/track`, "/reports/day-summary"],
  );
  assert.deepEqual(http.calls[3].request.query, { day: "2026-11-24", vehicle_id: vehicleId });
  assert.throws(() => tripReads.daySummary("24/11/2026"));
  assert.throws(() => tripReads.track("../../me"));
});

test("Full map opened for one bus centres on it, and Money opens only where navigation offers it", () => {
  const pins = layers.vehiclePins(status.items);
  assert.deepEqual(layers.focusOn(pins, stopped.vehicle_id), {
    lat: stopped.position.lat,
    lon: stopped.position.lon,
  });
  assert.equal(layers.focusOn(pins, unshared.vehicle_id), null);
  assert.equal(layers.focusOn(pins, null), null);
  assert.deepEqual(routes.fullMapTarget(stopped.vehicle_id), {
    screen: "FullMap",
    params: { vehicleId: stopped.vehicle_id },
  });
  assert.deepEqual(routes.fullMapTarget(), { screen: "FullMap", params: undefined });
  assert.equal(routes.canOpenMoney(["payments_view"], true, false), true);
  assert.equal(routes.canOpenMoney(["payments_view"], false, false), false);
  assert.equal(routes.canOpenMoney(["payments_view"], false, true), true);
  assert.equal(routes.canOpenMoney(["fleet_view"], true, true), false);
});
