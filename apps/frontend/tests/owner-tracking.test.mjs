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
const { ApiError } = await load("packages/api-client/src/client.ts");
const { pollDelayAfter } = await load("packages/api-client/src/polling.ts");
const { LiveRefresh } = await load("packages/native-runtime/src/refresh.ts");
const { GLANCE_MAP_REFRESH_MS, WATCHED_MAP_REFRESH_MS } = await load(
  "apps/mobile/owner/src/map/refresh.ts",
);
const source = (file) => fs.readFileSync(path.join(process.env.RADA_SOURCE_ROOT, file), "utf8");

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

test("the rules preview only reads, and a day's read asks for one vehicle on one date", async () => {
  const vehicleId = stopped.vehicle_id;
  const trip = {
    started_at: "2026-12-01T05:00:00Z",
    ended_at: "2026-12-01T05:40:00Z",
    start_zone: "Odeon",
    end_zone: null,
    status: "partial",
    close_reason: "returned_to_origin",
    distance_m: 1500,
  };
  const http = recorder({
    "/trips/rules-preview": { preview: null, days: [] },
    "/trips/rules-preview/day": { built: [], current: [trip], proposed: [trip] },
  });
  const tripReads = trips.createTripsGateway(http);
  assert.deepEqual(await tripReads.rulesPreview(), { preview: null, days: [] });
  const day = await tripReads.rulesPreviewDay(vehicleId, "2026-12-01");
  assert.deepEqual(day, { built: [], current: [trip], proposed: [trip] });
  const oldShape = trips.createTripsGateway(
    recorder({ "/trips/rules-preview/day": { built: [], proposed: [trip] } }),
  );
  await assert.rejects(oldShape.rulesPreviewDay(vehicleId, "2026-12-01"));
  assert.deepEqual(http.calls[1].request.query, { vehicle_id: vehicleId, day: "2026-12-01" });
  assert.throws(() => tripReads.rulesPreviewDay("../me", "2026-12-01"));
  assert.throws(() => tripReads.rulesPreviewDay(vehicleId, "01/12/2026"));
  for (const key of ["rulesPreview", "rulesPreviewDay"]) {
    assert.ok(contracts.isOperationAvailable(key), key);
  }
  for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
    assert.ok(!contracts.matchOperation(method, "/trips/rules-preview"), method);
  }
});

test("the preview's change is the proposal against the rules in force, never against the trips as shown", () => {
  const side = (n, done) => ({ trips: n, done, km: 10 });
  const day = { built: side(9, 0), current: side(4, 1), proposed: side(3, 3) };
  assert.equal(trips.proposalChange(day), "−1 trips, +2 done");
  assert.equal(trips.proposalChange({ ...day, proposed: side(4, 1) }), "Same count");
  assert.equal(trips.proposalChange({ ...day, proposed: side(6, 1) }), "+2 trips");
});

test("trips as shown name their zone sets only when they differ from the preview's", () => {
  assert.equal(trips.shownZonesNote([], 21), null);
  assert.equal(trips.shownZonesNote([21], 21), null);
  assert.equal(trips.shownZonesNote([18], 21), "on zones v18");
  assert.equal(trips.shownZonesNote([19, 21], 21), "on zones v19, v21");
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

function fakeTimers() {
  let now = 0;
  let next = 1;
  const pending = new Map();

  return {
    timers: {
      now: () => now,
      random: () => 1,
      setTimeout: (run, ms) => {
        pending.set(next, { at: now + ms, run });

        return next++;
      },
      clearTimeout: (id) => pending.delete(id),
    },
    pending: () => pending.size,
    advance(ms) {
      const until = now + ms;
      for (;;) {
        const [due] = [...pending.entries()]
          .filter(([, timer]) => timer.at <= until)
          .sort((a, b) => a[1].at - b[1].at);
        if (!due) {
          break;
        }
        pending.delete(due[0]);
        now = due[1].at;
        due[1].run();
      }
      now = until;
    },
  };
}

/** A screen whose re-read starts as soon as it is asked for, as `useNativeQuery` does; the test settles each read. */
function watchedMap(intervalMs = 20_000) {
  const clock = fakeTimers();
  const reads = [];
  const refresh = new LiveRefresh(
    intervalMs,
    () => {
      reads.push(clock.timers.now());
      refresh.started();
    },
    clock.timers,
  );
  refresh.watch(true);
  refresh.started();
  refresh.succeeded();

  return { clock, reads, refresh };
}

const outage = new ApiError(503, "network_unavailable", null, "unavailable");

test("the live map reads again every interval while in sight, and never while hidden or in the background", () => {
  const { clock, reads, refresh } = watchedMap();
  clock.advance(20_000);
  assert.deepEqual(reads, [20_000]);
  refresh.succeeded();
  clock.advance(20_000);
  assert.deepEqual(reads, [20_000, 40_000]);
  refresh.succeeded();
  refresh.watch(false);
  assert.equal(clock.pending(), 0);
  clock.advance(600_000);
  assert.equal(reads.length, 2);
  refresh.watch(true);
  clock.advance(0);
  assert.equal(reads.length, 3, "back in sight long after a read was due, it reads at once");
  refresh.succeeded();
  clock.advance(5_000);
  refresh.watch(false);
  refresh.watch(true);
  clock.advance(0);
  assert.equal(reads.length, 3, "a glance away does not read early");
  clock.advance(15_000);
  assert.equal(reads.length, 4);
  refresh.stop();
  assert.equal(clock.pending(), 0);
});

test("a read the owner starts moves the next refresh back, and none starts while a read is out", () => {
  const { clock, reads, refresh } = watchedMap();
  clock.advance(15_000);
  refresh.started();
  clock.advance(60_000);
  assert.deepEqual(reads, [], "a pull to refresh still out holds the schedule");
  refresh.succeeded();
  clock.advance(19_999);
  assert.deepEqual(reads, []);
  clock.advance(1);
  assert.deepEqual(reads, [95_000]);
});

test("a failed refresh keeps the map trying, further apart each time, and a refusal stops it until a read works", () => {
  const { clock, reads, refresh } = watchedMap();
  clock.advance(20_000);
  refresh.failed(outage);
  clock.advance(39_999);
  assert.equal(reads.length, 1);
  clock.advance(1);
  assert.equal(reads.length, 2);
  refresh.failed(outage);
  clock.advance(79_999);
  assert.equal(reads.length, 2);
  clock.advance(1);
  assert.equal(reads.length, 3);
  refresh.succeeded();
  clock.advance(20_000);
  assert.equal(reads.length, 4, "one good read brings the interval back");
  refresh.failed(new ApiError(403, "permission_denied"));
  clock.advance(86_400_000);
  assert.equal(reads.length, 4);
  refresh.started();
  refresh.succeeded();
  clock.advance(20_000);
  assert.equal(reads.length, 5);
});

test("a refused refresh waits out the wait the server names, including the daily allowance", () => {
  assert.equal(pollDelayAfter(outage, 20_000, 1, 1), 40_000);
  assert.equal(pollDelayAfter(outage, 20_000, 9, 1), 300_000);
  assert.equal(
    pollDelayAfter(new ApiError(429, "rate_limited", null, "rejected", 90), 20_000, 1, 1),
    90_000,
  );
  assert.equal(
    pollDelayAfter(new ApiError(429, "rate_limited", null, "rejected", 1), 20_000, 1, 1),
    40_000,
  );
  assert.equal(pollDelayAfter(new ApiError(401, "unauthenticated"), 20_000, 1, 1), null);
  assert.equal(pollDelayAfter(new ApiError(403, "feature_off"), 20_000, 1, 1), null);
  assert.equal(pollDelayAfter(new Error("dropped"), 20_000, 1, 1), 40_000);
  const untilTomorrow = 6 * 3_600;
  const { clock, reads, refresh } = watchedMap();
  clock.advance(20_000);
  refresh.failed(new ApiError(429, "budget_exhausted", null, "rejected", untilTomorrow));
  clock.advance(untilTomorrow * 1_000 - 1);
  assert.equal(reads.length, 1, "no call is spent while the allowance is used up");
  clock.advance(1);
  assert.equal(reads.length, 2);
});

test("watching a map for a working day stays well inside the live maps' daily pool", () => {
  const budget = Number(
    /api_daily_budget_live_reads: int = (\d+)/.exec(source("../api/rada/core/settings.py"))?.[1],
  );
  assert.ok(budget > 0, "the live maps' daily pool is read from the API settings");
  assert.match(
    source("../api/rada/api/routers/live.py"),
    /Depends\(daily_pool\("live"\)\), Depends\(requires\(/,
    "the API charges live map reads to that pool, not the owner's own allowance",
  );
  for (const cadence of [WATCHED_MAP_REFRESH_MS, GLANCE_MAP_REFRESH_MS]) {
    assert.ok(cadence >= 15_000 && cadence <= 30_000, String(cadence));
  }
  assert.ok(GLANCE_MAP_REFRESH_MS >= WATCHED_MAP_REFRESH_MS);
  const eightHours = (8 * 3_600_000) / WATCHED_MAP_REFRESH_MS;
  assert.ok(eightHours <= budget * 0.75, `${eightHours} of ${budget}`);
});

test("a refresh moves each bus's own pin, and the map follows only until the owner moves it", () => {
  const moved = status.items.map((item) =>
    item.position
      ? { ...item, position: { ...item.position, lat: item.position.lat + 0.003 } }
      : item,
  );
  const before = layers.vehiclePins(status.items);
  const after = layers.vehiclePins(moved);
  assert.deepEqual(
    after.map((pin) => pin.key),
    before.map((pin) => pin.key),
  );
  assert.ok(after.every((pin, index) => pin.lat !== before[index].lat));
  const map = source("packages/ui-native/src/map.tsx");
  assert.match(map, /<Marker\s+key=\{pin\.key\}/);
  assert.match(map, /!movedByHand\.current && !sameView\(shown\.current, region\)/);
  assert.match(map, /details\?\.isGesture[\s\S]{0,80}movedByHand\.current = true/);
});

test("only the full map, the vehicle map and Home's map refresh, quietly, and only their live positions", () => {
  const screens = {
    "apps/mobile/owner/src/map/index.tsx": "WATCHED_MAP_REFRESH_MS",
    "apps/mobile/owner/src/vehicle/index.tsx": "WATCHED_MAP_REFRESH_MS",
    "apps/mobile/owner/src/home/index.tsx": "GLANCE_MAP_REFRESH_MS",
  };
  for (const [file, cadence] of Object.entries(screens)) {
    const calls = source(file).match(/useOperationQuery\([^;]*?\n {2}\);/g) ?? [];
    const refreshed = calls.filter((call) => call.includes("refreshEveryMs"));
    assert.equal(refreshed.length, 1, file);
    assert.match(refreshed[0], /"liveStatus"/);
    assert.match(refreshed[0], new RegExp(`\\{ refreshEveryMs: ${cadence} \\}`));
  }
  const owner = path.join(process.env.RADA_SOURCE_ROOT, "apps/mobile/owner/src");
  const polling = fs
    .readdirSync(owner, { recursive: true })
    .filter((file) => /\.tsx?$/.test(file))
    .filter((file) => /refreshEveryMs:/.test(fs.readFileSync(path.join(owner, file), "utf8")))
    .map((file) => file.split(path.sep).join("/"))
    .sort();
  assert.deepEqual(polling, [
    "home/index.tsx",
    "map/data.ts",
    "map/index.tsx",
    "vehicle/index.tsx",
  ]);
  const query = source("packages/native-runtime/src/query.ts");
  assert.match(query, /if \(!silent\) \{\s*setState/);
  assert.match(query, /refresh\?\.watch\(!paused && front\)/);
});
