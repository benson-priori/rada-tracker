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
const { between, fitRegion, glides } = await load("packages/ui-native/src/map-region.ts");
const area = await load("apps/mobile/owner/src/map/area.ts");
const { AreaStart } = await load("apps/mobile/owner/src/map/area-start.ts");
const naming = await load("apps/mobile/owner/src/map/name-place.ts");
const follow = await load("apps/mobile/owner/src/map/follow.ts");
const routes = await load("apps/mobile/owner/src/map/routes.ts");
const layers = await load("apps/mobile/owner/src/map/layers.ts");
const busLooks = await load("apps/mobile/owner/src/map/bus-looks.ts");
const { statusColors } = await load("packages/design-tokens/src/index.ts");
const alerts = await load("features/alerts/src/index.ts");
const { fleetEmptyText } = await load("apps/mobile/owner/src/fleet/empty.ts");
const { emptyNote, NOT_LOADED_TEXT } = await load("apps/mobile/owner/src/map/empty-note.ts");
const copy = await load("apps/mobile/owner/src/alerts/copy.ts");
const flags = await load("apps/mobile/owner/src/vehicle/flags.ts");
const { ApiError } = await load("packages/api-client/src/client.ts");
const { pollDelayAfter } = await load("packages/api-client/src/polling.ts");
const { LiveRefresh } = await load("packages/native-runtime/src/refresh.ts");
const {
  FOLLOWED_BUS_REFRESH_MS,
  FOLLOWED_TRIP_REFRESH_MS,
  GLANCE_MAP_REFRESH_MS,
  WATCHED_MAP_REFRESH_MS,
} = await load("apps/mobile/owner/src/map/refresh.ts");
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
const [idleAlert, silentAlert, unpoweredAlert] = contracts.AlertsOutSchema.parse(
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

test("the fleet sorts by km, trips or dead km today, with vehicles that have no figures last", () => {
  const rows = [
    { vehicle_id: "a", plate: "KAA 001A" },
    { vehicle_id: "b", plate: "KAA 002B" },
    { vehicle_id: "c", plate: "KAA 003C" },
  ];
  const days = [
    { vehicle_id: "a", km_m: 50_000, trip_distance_m: 48_000, trips_done: 2 },
    { vehicle_id: "b", km_m: 30_000, trip_distance_m: 10_000, trips_done: 5 },
  ];
  const plates = (sort) => fleet.sortFleet(rows, days, sort).map((row) => row.plate);
  assert.deepEqual(plates("km"), ["KAA 001A", "KAA 002B", "KAA 003C"]);
  assert.deepEqual(plates("trips"), ["KAA 002B", "KAA 001A", "KAA 003C"]);
  assert.deepEqual(plates("dead"), ["KAA 002B", "KAA 001A", "KAA 003C"]);
  assert.deepEqual(
    fleet.sortFleet(rows, undefined, "km").map((row) => row.plate),
    ["KAA 001A", "KAA 002B", "KAA 003C"],
  );
  assert.deepEqual(fleet.FLEET_SORTS.map(fleet.sortLabel), [
    "Most km today",
    "Most trips today",
    "Most dead km today",
  ]);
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
  const [pin] = layers.vehiclePins(status.items, { open: (vehicleId) => opened.push(vehicleId) });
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

test("each bus is drawn the way this phone chose, and its plate keeps its status colour", () => {
  const blue = busLooks.BUS_COLORS[0].color;
  const styles = busLooks.withBusStyle({}, stopped.vehicle_id, { look: "arrow", color: blue });
  const [chosen, plain] = layers.vehiclePins(status.items, { styles });
  assert.equal(chosen.color, blue);
  assert.deepEqual([chosen.bus.look, chosen.bus.status], ["arrow", statusColors.stopped]);
  assert.deepEqual([plain.color, plain.bus.look], [statusColors.offline, "bus"]);
  assert.deepEqual(
    busLooks.withBusStyle(styles, stopped.vehicle_id, busLooks.DEFAULT_BUS_STYLE),
    {},
  );
});

test("the looks kept on the phone are read safely: anything not offered is left out", () => {
  const blue = busLooks.BUS_COLORS[0].color;
  assert.deepEqual(busLooks.readBusStyles(null), {});
  assert.deepEqual(busLooks.readBusStyles("{not json"), {});
  assert.deepEqual(busLooks.readBusStyles("[]"), {});
  assert.deepEqual(
    busLooks.readBusStyles(
      JSON.stringify({
        a: { look: "dot", color: blue },
        b: { look: "dot", color: null },
        c: { look: "rocket", color: null },
        d: { look: "bus", color: "url(javascript:1)" },
        e: "bus",
      }),
    ),
    { a: { look: "dot", color: blue }, b: { look: "dot", color: null } },
  );
  const many = Object.fromEntries(
    Array.from({ length: 600 }, (_, index) => [`v${index}`, { look: "dot", color: null }]),
  );
  assert.equal(Object.keys(busLooks.readBusStyles(JSON.stringify(many))).length, 500);
  assert.deepEqual(busLooks.busStyleFor({}, "x"), busLooks.DEFAULT_BUS_STYLE);
});

test("tapping a bus on Home opens its page, which starts from the fleet's last positions", () => {
  assert.match(
    source("apps/mobile/owner/src/home/index.tsx"),
    /open: \(vehicleId\) => open\(vehicleTarget\(vehicleId\)\)/,
  );
  const data = source("apps/mobile/owner/src/map/data.ts");
  assert.match(data, /SHARED_READS = new Set\(\["liveStatus", "liveLayers"\]\)/);
  assert.match(data, /seed: memory/);
});

test("the full map hides its header, so it carries its own back button clear of the notch", () => {
  const nav = source("apps/mobile/owner/src/navigation/index.tsx");
  assert.match(nav, /name="FullMap"[^/]*headerShown: false/);
  const map = source("apps/mobile/owner/src/map/index.tsx");
  assert.match(map, /<BackToHome \/>/);
  assert.match(map, /accessibilityLabel="Back"/);
  assert.match(map, /navigation\.goBack\(\)/);
  assert.match(map, /top: insets\.top/);
});

test("the bus, trip and live pages carry a Home button that returns to the Home tab in one tap", () => {
  const nav = source("apps/mobile/owner/src/navigation/index.tsx");
  for (const name of ["Vehicle", "Trip", "Follow"]) {
    assert.match(nav, new RegExp(`name="${name}"[^/]*options=\\{withHome\\(`));
  }
  assert.match(nav, /accessibilityLabel="Home"/);
  assert.match(nav, /navigation\.popTo\("Tabs", \{ screen: "Home" \}\)/);
});

test("a vehicle is drawn as a bus with its plate, facing its last heading, and is said to head there only while it moves", () => {
  const heading = (kind, degrees) => ({
    ...stopped,
    status: kind,
    position: { ...stopped.position, heading: degrees },
  });
  for (const kind of fleet.FLEET_STATUSES) {
    const vehicle = heading(kind, 270);
    const [pin] = layers.vehiclePins([vehicle]);
    assert.deepEqual(pin.bus, {
      plate: vehicle.plate,
      heading: 270,
      look: "bus",
      status: statusColors[kind],
    });
    assert.equal(pin.description.endsWith(" · heading west"), kind === "live", kind);
  }
  assert.equal(layers.vehiclePins([heading("live", null)])[0].bus.heading, null);
  assert.match(
    layers.pinLine(heading("live", 270)),
    /^Reporting · since \d{2}:\d{2} · heading west$/,
  );
  assert.equal(
    layers.pinLine({ ...heading("live", 45), since: null }),
    "Reporting · heading north-east",
  );
  assert.equal(layers.pinLine({ ...heading("live", null), since: null }), "Reporting");
  assert.equal(
    layers.pinLine({ status: "live", place_name: null, since: null, position: null }),
    "Reporting",
  );
});

test("a heading is said as the nearest of eight directions, all the way round", () => {
  const said = (degrees) =>
    fleet.headingLine({ status: "live", position: { ...stopped.position, heading: degrees } });
  assert.deepEqual(
    [0, 22, 23, 90, 135, 180, 225, 270, 315, 337, 338, 360].map(said),
    [
      "north",
      "north",
      "north-east",
      "east",
      "south-east",
      "south",
      "south-west",
      "west",
      "north-west",
      "north-west",
      "north",
      "north",
    ].map((word) => `heading ${word}`),
  );
});

test("only a vehicle's pin is a bus: a trip's ends and a place being named stay plain", () => {
  const map = source("packages/ui-native/src/map.tsx");
  assert.match(map, /bus\?: BusMark/);
  assert.match(map, /rotate: `\$\{bus\.heading \?\? 0\}deg`/);
  for (const screen of ["trip/index.tsx", "map/name-area-screen.tsx"]) {
    assert.ok(!/\bbus:/.test(source(`apps/mobile/owner/src/${screen}`)), screen);
  }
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
  assert.equal(lines.kmDriven, "103.4");
  assert.equal(lines.averageTrip, "49 min");
  assert.match(lines.mpesa, /12,400/);
  assert.match(lines.perTrip, /3,100/);
  const view = trips.trackView(track);
  assert.equal(view.completeness, "Partial");
  assert.equal(view.note, null);
  assert.equal(view.line.length, track.points.length);
  assert.deepEqual(view.start, track.start);
});

test("a vehicle shows every km it drove, on a trip or not", () => {
  const [onTrips, , offTrips] = summary.vehicles;
  assert.equal(trips.dayLines(onTrips).kmDriven, "62.7");
  assert.equal(trips.drivenLine(onTrips), "62.7 km");
  assert.equal(offTrips.trips_done, 0);
  assert.equal(trips.drivenLine(offTrips), "12.3 km");
  assert.equal(trips.drivenLine({ ...offTrips, km_m: 49 }), null);
});

test("the km driven splits into the share on trips and the other moves", () => {
  const day = { ...summary.vehicles[0], km_m: 48_000, trip_distance_m: 41_100 };
  assert.deepEqual(trips.kmSplit(day), { driven: "48.0", onTripsPercent: 86, otherKm: "6.9" });
  assert.deepEqual(trips.kmSplit({ ...day, trip_distance_m: 60_000 }), {
    driven: "48.0",
    onTripsPercent: 100,
    otherKm: "0.0",
  });
  assert.equal(trips.kmSplit({ ...day, km_m: 49 }), null);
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
  assert.equal(silent.text, "Last report 10:02. Check or relink the tracker");
  const unpowered = alerts.alertLine(unpoweredAlert);
  assert.equal(unpowered.title, "KAA 003C not reporting");
  assert.equal(
    unpowered.text,
    "The tracker lost power. Last report 09:15. Check its wiring and the bus battery",
  );
  assert.equal(
    alerts.alertLine({ ...silentAlert, reason: "not_known_yet" }).text,
    silent.text,
    "a reason this app does not know reads as none",
  );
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

test("a followed bus is centred on, and Money opens only where navigation offers it", () => {
  const pins = layers.vehiclePins(status.items);
  assert.deepEqual(layers.focusOn(pins, stopped.vehicle_id), {
    lat: stopped.position.lat,
    lon: stopped.position.lon,
  });
  assert.equal(layers.focusOn(pins, unshared.vehicle_id), null);
  assert.equal(layers.focusOn(pins, null), null);
  assert.deepEqual(routes.followTarget(stopped.vehicle_id), {
    screen: "Follow",
    params: { vehicleId: stopped.vehicle_id },
  });
  assert.deepEqual(routes.fullMapTarget, { screen: "FullMap", params: undefined });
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
  const followed =
    (8 * 3_600_000) / FOLLOWED_BUS_REFRESH_MS + (8 * 3_600_000) / FOLLOWED_TRIP_REFRESH_MS;
  assert.ok(followed <= budget * 0.5, `${followed} of ${budget}`);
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
  assert.match(map, /<PinMarker\s+key=\{pin\.key\}/);
  assert.match(map, /!movedByHand\.current && !sameView\(shown\.current, region\)/);
  assert.match(map, /details\?\.isGesture[\s\S]{0,80}movedByHand\.current = true/);
});

test("a followed bus leaves one line behind it and says how fast, how long and how far", () => {
  const at = (time, lat) => ({ lat, lon: 36.8, heading: null, speed_kmh: 25, time });
  const first = at("2026-12-15T07:50:00Z", -1.25);
  const second = at("2026-12-15T07:50:10Z", -1.251);
  const trail = follow.extendTrail(follow.extendTrail([], first), second);
  assert.equal(trail.length, 2);
  assert.equal(follow.extendTrail(trail, second), trail, "a repeated fix adds nothing");
  assert.equal(follow.extendTrail(trail, first), trail, "nor does an older one");
  assert.equal(follow.extendTrail(trail, null), trail);
  const points = [
    { lat: -1.24, lon: 36.8, time: "2026-12-15T07:40:00Z" },
    { lat: -1.25, lon: 36.8, time: "2026-12-15T07:50:00Z" },
  ];
  assert.deepEqual(
    follow.followLine({ points }, trail).map((point) => point.lat),
    [-1.24, -1.25, -1.251],
  );
  assert.equal(follow.followLine(null, trail).length, 2);

  const now = Date.parse("2026-12-15T07:53:00Z");
  const trip = { started_at: "2026-12-15T07:40:00Z", start_zone: "Mirema", distance_m: 8380 };
  const moving = { status: "live", position: second };
  const figures = follow.followFigures(moving, trip, now);
  assert.deepEqual(
    figures.items.map((item) => item.value),
    ["25 km/h", "13 min", "8.4 km"],
  );
  assert.match(figures.trip, /^Trip started from Mirema at 10:40/);
  const parked = follow.followFigures(moving, null, now);
  assert.deepEqual(
    parked.items.map((item) => item.value),
    ["25 km/h", "–", "–"],
  );
  assert.equal(
    follow.followFigures({ ...moving, status: "offline" }, null, now).items[0].value,
    "–",
    "a silent tracker's last speed is not shown as its speed now",
  );
  assert.equal(follow.tripTime("2026-12-15T06:40:00Z", now), "1 h 13 min");
  assert.equal(follow.agoLine("2026-12-15T07:52:50Z", now), "Updated just now");
  assert.equal(follow.agoLine("2026-12-15T07:53:20Z", now), "Updated just now");
  assert.equal(follow.agoLine("2026-12-15T07:52:20Z", now), "Updated 40 s ago");
  assert.equal(follow.agoLine("2026-12-15T07:43:00Z", now), "Updated 10 min ago");
  assert.match(follow.agoLine("2026-12-15T05:53:00Z", now), /^Last seen at 08:53/);
  assert.equal(new URL(follow.directionsUrl(first)).searchParams.get("destination"), "-1.25,36.8");
});

test("a followed pin glides along a drive and jumps over a silence", () => {
  const from = { lat: -1.25, lon: 36.8 };
  const near = { lat: -1.251, lon: 36.802 };
  assert.equal(glides(from, near), true);
  assert.equal(glides(from, from), false);
  assert.equal(glides(from, { lat: -1.35, lon: 36.8 }), false);
  assert.deepEqual(between(from, near, 0), from);
  assert.deepEqual(between(from, near, 2), between(from, near, 1));
  assert.ok(Math.abs(between(from, near, 0.5).lat - -1.2505) < 1e-9);
});

test("only the full map, the followed bus, the vehicle map and Home's map refresh, quietly, and only their live positions", () => {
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
  const followed = source("apps/mobile/owner/src/map/follow-screen.tsx");
  const reads = followed.match(/useOperationQuery\([^;]*?\n {2}\);/g) ?? [];
  assert.deepEqual(
    reads
      .filter((call) => call.includes("refreshEveryMs"))
      .map((call) => /"(\w+)"/.exec(call)?.[1]),
    ["liveStatus", "liveTrips"],
    "both are charged to the live maps' pool; the track is read once a trip",
  );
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
    "map/follow-screen.tsx",
    "map/index.tsx",
    "vehicle/index.tsx",
  ]);
  const query = source("packages/native-runtime/src/query.ts");
  assert.match(query, /if \(!silent\) \{\s*setState/);
  assert.match(query, /refresh\?\.watch\(!paused && front\)/);
});

test("a stretch becomes one circle that holds both of its ends", () => {
  const start = { lat: -1.28, lon: 36.82 };
  const end = { lat: -1.28, lon: 36.829 };
  const whole = area.stretchArea(start, end);

  assert.equal(whole.lat, -1.28);
  assert.ok(Math.abs(whole.lon - 36.8245) < 1e-9);
  assert.equal(whole.radiusM % 10, 0);
  for (const point of [start, end]) {
    assert.ok(area.metresBetween(whole, point) + 25 < whole.radiusM);
  }
  assert.equal(area.stretchArea(start, start).radiusM, 50);
});

test("a stretch longer than two kilometres is refused before it is saved", () => {
  const start = { lat: -1.28, lon: 36.82 };

  assert.equal(area.stretchProblem(start, { lat: -1.28, lon: 36.8375 }), null);
  assert.match(area.stretchProblem(start, { lat: -1.28, lon: 36.84 }), /2\.2 km apart/);
});

test("a rough phone position and the places already there are said before saving", () => {
  const spot = { lat: -1.28, lon: 36.82, radiusM: 100 };

  assert.equal(area.roughFixLine(null, 100), null);
  assert.equal(area.roughFixLine(40, 100), null);
  assert.match(area.roughFixLine(180.4, 100), /about 180 m/);
  assert.match(area.roughFixLine(180.4, 100), /drag it or tap the map/);
  assert.equal(
    area.touchedLine(spot, [
      { name: "Near", lat: -1.2812, lon: 36.82, radiusM: 60 },
      { name: "Far", lat: -1.29, lon: 36.82, radiusM: 60 },
    ]),
    "This overlaps Near.",
  );
  assert.equal(area.touchedLine(spot, []), null);
});

test("the saved line says whether trips can end at the place", () => {
  assert.match(area.savedLine({ name: "Depot", main: true }), /trips can start and end there/);
  assert.match(area.savedLine({ name: "Yard", main: false }), /will not start or end a trip/);
});

test("a renamed place keeps its old name, unless another place goes by it", () => {
  const here = { id: "a", name: "Odeon", aliases: ["Town"], lat: -1.28, lon: 36.82, radiusM: 100 };
  const twin = { ...here, id: "b", name: "odeon", aliases: ["CBD"], lat: -1.2805, radiusM: 400 };
  const full = { ...here, aliases: Array.from({ length: 10 }, (_, at) => `Name ${at}`) };

  assert.equal(area.placeAt({ lat: -1.2801, lon: 36.82 }, [twin, here]), here);
  assert.equal(area.placeAt({ lat: -1.3, lon: 36.82 }, [twin, here]), null);
  assert.equal(area.placeCalled(" cbd ", [here, twin]), twin);
  assert.equal(area.placeCalled("Odeon", [here], "a"), null);
  assert.deepEqual(area.renamedTo(here, " town ", [here]), { name: "town", aliases: ["Odeon"] });
  assert.deepEqual(area.renamedTo(here, "Stage", [here, twin]).aliases, ["Town"]);
  assert.deepEqual(area.renamedTo(here, "ODEON", [here]), { name: "ODEON", aliases: ["Town"] });
  assert.deepEqual(area.renamedTo(full, "Stage", [full]).aliases, full.aliases);
  assert.deepEqual(area.alsoCalled(here, "Stage"), { name: "Odeon", aliases: ["Town", "Stage"] });
  assert.equal(area.alsoCalled(here, "town"), null);
  assert.equal(area.alsoCalled(full, "Stage"), null);
});

test("a place is renamed by its id, and the demo answers as the API does", async () => {
  const { createDemoZones } = await load("packages/demo-data/src/zones.ts");
  const id = "00000000-0000-4000-8000-000000000300";
  const spot = { lat: -1.28, lon: 36.82, radius_m: 100, main: true };
  const demo = createDemoZones([
    { ...spot, id, name: "Odeon" },
    { ...spot, id: id.replace(/300$/, "301"), name: "CBD", aliases: ["Town"] },
  ]);
  const calls = [];
  const editor = fleet.createZoneEditor({
    async request(path, decoder, { method, body }) {
      calls.push({ path, method, body });

      return decoder.parse(demo.respond("zoneNames", path, body));
    },
  });
  const names = { name: "Stage", aliases: ["Odeon"] };

  const zone = await editor.setNames(id, names);
  assert.deepEqual(calls, [{ path: `/fleet/zones/${id}/names`, method: "PUT", body: names }]);
  assert.deepEqual({ name: zone.name, aliases: zone.aliases, id: zone.id }, { ...names, id });
  await assert.rejects(
    editor.setNames(id, { name: "town", aliases: [] }),
    (error) => error instanceof ApiError && error.code === "zone_name_taken",
  );
});

test("the start of a stretch outlives a lock, for one account and two hours", () => {
  const starts = new AreaStart();
  const point = { lat: -1.28, lon: 36.82 };
  starts.keep("one", point, 0);

  assert.deepEqual(starts.read("one", 7_199_999), point);
  assert.equal(starts.read("two", 1), null);
  assert.equal(starts.read("one", 7_200_000), null);
  starts.forget();
  assert.equal(starts.read("one", 1), null);
});

const odeon = { id: "a", name: "Odeon", aliases: ["Town"], lat: -1.28, lon: 36.82, radiusM: 100 };
const cbd = { ...odeon, id: "b", name: "CBD", aliases: [] };
const full = { ...odeon, aliases: Array.from({ length: 10 }, (_, n) => `Name ${n}`) };
const form = {
  name: " Stage ",
  area: { lat: -1.3, lon: 36.8, radiusM: 150 },
  overnight: false,
  known: null,
  choice: null,
  places: [odeon, cbd],
};
const nothing = { change: null, problem: null, note: null };

test("a new place is saved only once its name, area and nights are answered", () => {
  assert.deepEqual(naming.planPlace({ ...form, name: "  " }), nothing);
  assert.deepEqual(naming.planPlace({ ...form, area: null }), nothing);
  assert.deepEqual(naming.planPlace({ ...form, overnight: undefined }), nothing);
  assert.deepEqual(naming.planPlace(form), {
    change: {
      kind: "area",
      input: { name: "Stage", lat: -1.3, lon: 36.8, radius_m: 150, overnight: false },
    },
    problem: null,
    note: null,
  });
  assert.equal(
    naming.planPlace({ ...form, overnight: null }).change.input.overnight,
    null,
    "a person who does not know says so, and the server decides",
  );
  const taken = naming.planPlace({ ...form, name: "town" });
  assert.equal(taken.change, null);
  assert.match(taken.problem, /already goes by town/);
});

test("a pin inside a named place asks first, then renames it, adds a name or makes another", () => {
  const at = (known, choice, name = "Stage", places = [known, cbd]) =>
    naming.planPlace({ ...form, known, choice, name, places, overnight: undefined });

  assert.deepEqual(at(odeon, null), nothing);
  assert.deepEqual(at(odeon, "rename"), {
    change: { kind: "names", zoneId: "a", names: { name: "Stage", aliases: ["Town", "Odeon"] } },
    problem: null,
    note: null,
  });
  assert.deepEqual(at(odeon, "also").change.names, { name: "Odeon", aliases: ["Town", "Stage"] });
  assert.deepEqual(at(odeon, "new"), nothing, "a different place still needs its nights answered");
  assert.match(at(odeon, "rename", "Odeon").problem, /its name already/);
  assert.match(at(odeon, "also", "town").problem, /goes by that name already/);
  assert.match(at(odeon, "rename", "cbd").problem, /Another place already goes by cbd/);
  assert.match(at(full, "also").problem, /10 other names/);
});

test("a rename that cannot keep the old name says so before it is saved", () => {
  const renamed = (known, places) =>
    naming.planPlace({ ...form, known, choice: "rename", places, overnight: undefined });

  const crowded = renamed(full, [full]);
  assert.deepEqual(crowded.change.names, { name: "Stage", aliases: full.aliases });
  assert.match(crowded.note, /Odeon will not be kept .* already has 10 other names/);
  const twin = { ...cbd, aliases: ["Odeon"] };
  const shared = renamed(odeon, [odeon, twin]);
  assert.deepEqual(shared.change.names.aliases, ["Town"]);
  assert.match(shared.note, /a different place uses it too/);
});

test("a place is saved only after the PIN is confirmed, and a refused PIN saves nothing", async () => {
  const calls = [];
  const session = { stepUp: async () => void calls.push("stepUp") };
  const zones = {
    nameArea: async (input) => {
      calls.push(["nameArea", input]);

      return { ...input, kind: "stage", aliases: [] };
    },
    setNames: async (id, names) => {
      calls.push(["setNames", id, names]);

      return { id, ...names };
    },
  };
  const { change } = naming.planPlace(form);
  const names = { name: "Stage", aliases: ["Odeon"] };

  assert.match(await naming.savePlace(session, zones, change), /Stage/);
  assert.equal(
    await naming.savePlace(session, zones, { kind: "names", zoneId: "a", names }),
    "This place is now called Stage. People also call it Odeon.",
  );
  assert.deepEqual(calls, [
    "stepUp",
    ["nameArea", change.input],
    "stepUp",
    ["setNames", "a", names],
  ]);

  calls.length = 0;
  const refused = { stepUp: () => Promise.reject(new ApiError(403, "step_up_required")) };
  await assert.rejects(naming.savePlace(refused, zones, change), { code: "step_up_required" });
  assert.deepEqual(calls, []);
});

test("a phone that times out is told it could not be found, and other faults pass through", () => {
  assert.equal(
    naming.fixProblem(new ApiError(408, "request_timeout")).code,
    "location_unavailable",
  );
  const refused = new ApiError(400, "location_permission_required");
  assert.equal(naming.fixProblem(refused), refused);
});

test("the map widens to show the whole area, and knows every place by all its names", () => {
  assert.equal(area.mapSpan(null), 0.006);
  assert.equal(area.mapSpan({ ...form.area, radiusM: 100 }), 0.006);
  const wide = area.mapSpan({ ...form.area, radiusM: 1_000 });
  assert.ok(wide * 111_320 > 2_000, "both edges of the circle fit");

  assert.deepEqual(layers.namedPlaces(null), []);
  const { radiusM, ...zone } = odeon;
  assert.deepEqual(layers.namedPlaces({ zones: [{ ...zone, radius_m: radiusM }], routes: [] }), [
    odeon,
  ]);
});

test("only a member who may edit places is shown the way to name one", () => {
  assert.deepEqual(routes.nameAreaTarget, { screen: "NameArea", params: undefined });
  assert.equal(routes.canNamePlaces(["zones_edit"], true, false), true);
  assert.equal(routes.canNamePlaces(["zones_edit"], false, false), false);
  assert.equal(routes.canNamePlaces(["zones_edit"], false, true), true);
  assert.equal(routes.canNamePlaces(["fleet_view"], true, true), false);

  const navigation = source("apps/mobile/owner/src/navigation/index.tsx");
  assert.match(navigation, /naming: fleet && canNamePlaces\(/);
  assert.match(navigation, /access\.naming \? \(\s*<Stack\.Screen\s+name="NameArea"/);
  assert.equal(navigation.match(/name="NameArea"/g).length, 1);
  assert.match(
    source("apps/mobile/owner/src/map/use-name-place.ts"),
    /canName = useCanNamePlaces\(\);[\s\S]*return canName \? nameHere : null;/,
  );
  for (const screen of ["map", "home"]) {
    const code = source(`apps/mobile/owner/src/${screen}/index.tsx`);
    assert.match(code, /nameHere = useNamePlace\(layers\.reload\)/);
    assert.match(code, /nameHere \? \(\s*<Pressable[^>]*onPress=\{nameHere\}/);
  }
});

test("a vehicle offers live tracking wherever it is listed, only once its position is known", () => {
  const parts = source("apps/mobile/owner/src/map/parts.tsx");
  assert.match(parts, /vehicle\.position \? <TrackButton [^>]*onPress=\{onTrack\} \/> : null/);
  assert.match(
    source("apps/mobile/owner/src/fleet/index.tsx"),
    /onTrack=\{\(\) => open\(followTarget\(/,
  );
  assert.match(source("apps/mobile/owner/src/home/index.tsx"), /onTrack=\{go\(followTarget\(/);
});
