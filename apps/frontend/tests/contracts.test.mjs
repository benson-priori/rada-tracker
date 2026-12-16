import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";
const load = (source) =>
  import(
    pathToFileURL(path.join(process.env.RADA_MODULE_BUILD, source.replace(/\.ts$/, ".mjs"))).href
  );
const contracts = await load("packages/contracts/src/index.ts");
const { AuthApi, SessionManager } = await load("packages/api-client/src/index.ts");
const { createDemoTransport, demoActor } = await load("packages/demo-data/src/index.ts");
const access = await load("packages/access/src/index.ts");
const { createOwnerServices } = await load("apps/web/owner/src/services.ts");
const { createOfficeServices } = await load("apps/web/office/src/services.ts");

test("identity reads decode generated sessions and revocation rejects invalid identifiers before transport", async () => {
  const calls = [];
  const office = createOfficeServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(path === "/sessions" ? { items: [] } : undefined);
    },
  });
  const signal = new AbortController().signal;
  assert.deepEqual(await office.identity.sessions(signal), { items: [] });
  assert.equal(calls[0].request.signal, signal);
  for (const id of ["../other", "not-a-uuid", "00000000-0000-4000-8000-000000000801/extra"]) {
    assert.throws(() => office.identity.revoke(id));
  }
  assert.equal(calls.length, 1);
  await office.identity.revoke("00000000-0000-4000-8000-000000000801");
  assert.deepEqual(calls[1], {
    path: "/sessions/00000000-0000-4000-8000-000000000801",
    request: { method: "DELETE" },
  });
});

test("a phone number normalises exactly as the API does, over the shared vectors", () => {
  const vectors = JSON.parse(
    fs.readFileSync(
      path.join(process.env.RADA_SOURCE_ROOT, "packages/contracts/vectors/phones.json"),
      "utf8",
    ),
  );
  for (const [raw, expected] of Object.entries(vectors.valid)) {
    assert.equal(contracts.normaliseKenyanPhone(raw), expected, raw);
    assert.ok(contracts.PhoneE164.safeParse(expected).success, expected);
  }
  for (const raw of vectors.invalid) {
    assert.equal(contracts.normaliseKenyanPhone(raw), null, raw);
  }
});

test("a PIN is judged exactly as the API judges it, over the shared vectors", () => {
  const vectors = JSON.parse(
    fs.readFileSync(
      path.join(process.env.RADA_SOURCE_ROOT, "packages/contracts/vectors/pins.json"),
      "utf8",
    ),
  );
  for (const pin of vectors.easy) {
    assert.ok(contracts.PinCode.safeParse(pin).success, pin);
    assert.equal(contracts.isEasyPin(pin), true, pin);
  }
  for (const pin of vectors.fine) {
    assert.ok(contracts.PinSetInputSchema.safeParse({ pin }).success, pin);
    assert.equal(contracts.isEasyPin(pin), false, pin);
  }
  for (const pin of vectors.invalid) {
    assert.equal(contracts.PinCode.safeParse(pin).success, false, pin);
  }
  assert.equal(
    contracts.PinSetInputSchema.safeParse({ pin: vectors.fine[0], user_id: "x" }).success,
    false,
  );
});

test("the owner sign-in turns 0712 345 678 and +254 712 345 678 into one stored form", () => {
  for (const typed of ["0712 345 678", "+254 712 345 678", "0712345678"]) {
    assert.equal(contracts.normaliseKenyanPhone(typed), "+254712345678", typed);
  }
});

test("the owner sign-in accepts 712 345 678 without the leading zero", () => {
  assert.equal(contracts.normaliseKenyanPhone("712 345 678"), "+254712345678");
});

test("trip exports use generated bounds and a deterministic safe filename", async () => {
  const calls = [];
  const csv = "\ufeffDay,Plate\r\n2026-10-29,KDA 001A\r\n";
  const owner = createOwnerServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(csv);
    },
  });
  const signal = new AbortController().signal;
  const result = await owner.reports.exportTrips({ to: "2026-10-29", days: 31 }, signal);
  assert.deepEqual(result, { csv, filename: "trips-2026-10-29-31d.csv" });
  assert.deepEqual(calls[0], {
    path: "/reports/trips.csv",
    request: { query: { to: "2026-10-29", days: 31 }, responseType: "csv", signal },
  });
  for (const params of [
    { to: "2026-02-30", days: 1 },
    { to: "2026-10-29\r\nX-Test: yes", days: 1 },
    { to: "2026-10-29", days: 0 },
    { to: "2026-10-29", days: 3661 },
    { to: "2026-10-29", days: 1.5 },
  ]) {
    await assert.rejects(owner.reports.exportTrips(params));
  }
  assert.equal(calls.length, 1);
});

test("the CSV route is literal, read-only, anchored and rejects extra queries", () => {
  const operation = contracts.matchOperation("GET", "/reports/trips.csv");
  assert.equal(operation.key, "tripExport");
  assert.equal(operation.confirmed, true);
  assert.equal(contracts.matchOperation("GET", "/reports/tripsXcsv"), undefined);
  assert.equal(contracts.matchOperation("POST", "/reports/trips.csv"), undefined);
  for (const query of [
    {},
    { to: "2026-10-29", days: "3661" },
    { to: "2026-10-29", tenant: "injected" },
  ]) {
    assert.throws(() => contracts.validateOperationQuery(operation, query));
  }
});
const { createInstallOperations, installationReadiness } = await load(
  "features/install/src/index.ts",
);
const { createTelemetryGateway } = await load("features/telemetry/src/index.ts");
const { nativeScopeKey } = await load("packages/native-runtime/src/scope.ts");
const { canRestoreNativeSession, forgetsDevice } = await load(
  "packages/native-runtime/src/restore.ts",
);
const { takingsBars, takingsGeometry } = await load("packages/ui-web/src/chart-data.ts");
const {
  CHECKPOINT_STYLE,
  checkpointFeatures,
  checkpointState,
  mapBounds,
  markerFeatures,
  markerState,
  popupLines,
  styleFont,
  zoneFeatures,
  zoneRing,
} = await load("packages/ui-web/src/map-data.ts");
const { POLL_MAX_MS, pollDelay, pollRetryable } = await load("packages/api-client/src/polling.ts");
const { createUiRecorder } = await load("packages/observability/src/index.ts");
const root = process.env.RADA_SOURCE_ROOT;
const evidence = JSON.parse(
  fs.readFileSync(path.join(root, "contracts/backend.snapshot.json"), "utf8"),
);
const fixtures = JSON.parse(
  fs.readFileSync(path.join(root, "packages/demo-data/src/fixtures.json"), "utf8"),
);
const tokenPair = {
  access_token: `rada_at_${"a".repeat(43)}`,
  refresh_token: `rada_rt_${"b".repeat(43)}`,
  token_type: "Bearer",
  expires_in: 900,
  kind: "mobile",
  session_id: fixtures.data.sessions[0].session_id,
  new_device: false,
};
test("all 25 generated model field sets match the supplied Python evidence", () => {
  let checked = 0;
  for (const [source, fields] of Object.entries(evidence.models)) {
    const match = source.match(/^rada\/(\w+)\/(?:models|admin)\.py:(\w+)$/);
    if (!match) {
      continue;
    }
    const prefix = match[1][0].toUpperCase() + match[1].slice(1);
    const schema = contracts[`${prefix}${match[2]}Schema`];
    if (!schema) {
      continue;
    }
    assert.deepEqual(Object.keys(schema.shape).sort(), Object.keys(fields).sort(), source);
    checked += 1;
  }
  assert.equal(checked, 25);
});
test("auth response field sets match the actual API models", () => {
  for (const [schema, model] of [
    [contracts.TokenPairSchema, "TokenPairOut"],
    [contracts.MeSchema, "MeOut"],
    [contracts.PendingStaffLoginSchema, "PendingLoginOut"],
    [contracts.SessionInfoSchema, "SessionOut"],
  ]) {
    const expected = Object.keys(evidence.models[`rada/api/security/models.py:${model}`]);
    if (model === "PendingLoginOut" && !expected.includes("code")) {
      expected.push("code");
    }
    if (model === "MeOut" && !expected.includes("kinds")) {
      expected.push("kinds");
    }
    assert.deepEqual(Object.keys(schema.shape).sort(), expected.sort());
  }
});
const multiRole = () => ({
  ...demoActor("owner"),
  kind: "staff",
  kinds: ["staff", "owner_user", "technician"],
  permissions: ["fleet_view", "customers_view"],
});
test("a signed-in user may hold several kinds and the list decodes, defaulting to empty", () => {
  const me = contracts.MeSchema.parse(multiRole());
  assert.deepEqual(me.kinds, ["staff", "owner_user", "technician"]);
  const older = { ...multiRole(), kinds: undefined };
  assert.deepEqual(contracts.MeSchema.parse(older).kinds, []);
  assert.equal(contracts.MeSchema.safeParse({ ...multiRole(), kinds: ["wizard"] }).success, false);
});
test("surface choice uses every kind held, falling back to the scalar kind for an older API", () => {
  const me = contracts.MeSchema.parse(multiRole());
  for (const kind of ["owner_user", "staff", "technician"]) {
    assert.equal(access.holdsKind(me, kind), true);
  }
  assert.equal(access.holdsKind(me, "support_grant"), false);
  const older = contracts.MeSchema.parse({ ...multiRole(), kinds: undefined, kind: "staff" });
  assert.deepEqual(access.actorKinds(older), ["staff"]);
  assert.equal(access.holdsKind(older, "owner_user"), false);
  assert.equal(access.holdsKind(null, "staff"), false);
});
test("visibility follows the union of permissions, never the scalar kind, and denies when absent", () => {
  const me = contracts.MeSchema.parse(multiRole());
  assert.equal(access.can(me, "fleet_view"), true);
  assert.equal(access.can(me, "customers_view"), true);
  assert.equal(access.can(me, "payments_view"), false);
  assert.equal(access.can(me, null), true);
  assert.equal(access.can(null, "fleet_view"), false);
  assert.equal(access.can(null, null), false);
  assert.equal(access.can({ ...me, permissions: [] }, "fleet_view"), false);
  const owner = contracts.MeSchema.parse({
    ...multiRole(),
    kind: "owner_user",
    permissions: ["customers_view"],
  });
  assert.equal(access.can(owner, "fleet_view"), false);
  const visible = (nav, actor) =>
    nav.filter((item) => access.can(actor, item.permission)).map((item) => item.label);
  assert.deepEqual(visible(access.OWNER_NAV, me), [
    "Overview",
    "Vehicles",
    "Trips",
    "Alerts",
    "Reports",
    "Rules preview",
    "Zones",
    "Account",
  ]);
  assert.deepEqual(visible(access.OFFICE_NAV, me), ["Customers", "Account"]);
});
test("an on-screen sign-in code decodes, and a reply without one still does", () => {
  const sent = { status: "sent_if_registered" };
  assert.deepEqual(contracts.OtpSentSchema.parse({ ...sent, code: "048213" }), {
    ...sent,
    code: "048213",
  });
  assert.deepEqual(contracts.OtpSentSchema.parse(sent), sent);
  assert.equal(contracts.OtpSentSchema.safeParse({ ...sent, code: "dddddd" }).success, false);
});
test("opaque Rada tokens reject JWT-shaped and incorrect token families", () => {
  assert.equal(contracts.TokenPairSchema.safeParse(tokenPair).success, true);
  for (const access_token of [
    "eyJhbGciOiJIUzI1NiJ9.payload.signature",
    tokenPair.refresh_token,
    "rada_at_short",
  ]) {
    assert.equal(
      contracts.TokenPairSchema.safeParse({
        ...tokenPair,
        access_token,
      }).success,
      false,
    );
  }
});
test("hidden money remains null and unsafe numeric amounts are rejected", () => {
  const report = {
    ...fixtures.data.reports[0],
    taken_cents: null,
    cash_cents: null,
  };
  const result = contracts.ReportsFleetDaySchema.parse(report);
  assert.equal(result.taken_cents, null);
  assert.equal(result.cash_cents, null);
  assert.equal(
    contracts.HesabuRowOutSchema.safeParse({
      ...fixtures.data.hesabu[0],
      cash_cents: Number.MAX_SAFE_INTEGER + 1,
    }).success,
    false,
  );
  assert.equal(contracts.MinorUnits.safeParse(-1).success, false);
});
test("the pager offers the ends and the neighbours and never hides a single page", () => {
  assert.deepEqual(contracts.pageLinks(1, 1), [1]);
  assert.deepEqual(contracts.pageLinks(1, 3), [1, 2, 3]);
  assert.deepEqual(contracts.pageLinks(1, 10), [1, 2, "gap", 10]);
  assert.deepEqual(contracts.pageLinks(5, 10), [1, "gap", 4, 5, 6, "gap", 10]);
  assert.deepEqual(contracts.pageLinks(10, 10), [1, "gap", 9, 10]);
  assert.deepEqual(contracts.pageLinks(4, 7), [1, 2, 3, 4, 5, 6, 7]);
});
test("the pager counts pages and says which rows are showing", () => {
  assert.equal(contracts.pageCount(0, 25), 1);
  assert.equal(contracts.pageCount(25, 25), 1);
  assert.equal(contracts.pageCount(26, 25), 2);
  assert.equal(contracts.pageRange(1, 25, 0), "No results");
  assert.equal(contracts.pageRange(2, 25, 60), "Showing 26–50 of 60");
  assert.equal(contracts.pageRange(3, 25, 60), "Showing 51–60 of 60");
  assert.deepEqual([...contracts.PAGE_SIZES], [10, 25, 50, 100]);
  assert.ok(contracts.PAGE_SIZES.includes(contracts.DEFAULT_PAGE_SIZE));
});
test("the vehicle read takes a page and a search, and refuses a bad offset", () => {
  const operation = contracts.matchOperation("GET", "/fleet/vehicles");
  assert.deepEqual(
    contracts.validateOperationQuery(operation, { limit: "25", offset: "50", q: "295" }),
    { limit: 25, offset: 50, q: "295" },
  );
  assert.throws(() => contracts.validateOperationQuery(operation, { offset: "-1" }));
  assert.throws(() => contracts.validateOperationQuery(operation, { offset: "1000000000" }));
  assert.equal(contracts.ListParamsSchema.safeParse({ offset: -1 }).success, false);
  assert.equal(contracts.ListParamsSchema.safeParse({ offset: 1.5 }).success, false);
  assert.equal(contracts.pageQuery({ offset: 50 }).offset, 50);
});
test("list contracts bound pages and reject unexpected input", () => {
  assert.equal(contracts.pageQuery({}).limit, 50);
  assert.equal(
    contracts.ListParamsSchema.safeParse({
      limit: 101,
    }).success,
    false,
  );
  assert.equal(
    contracts.ListParamsSchema.safeParse({
      tenant_id: "injected",
    }).success,
    false,
  );
  assert.equal(
    contracts.ListParamsSchema.safeParse({
      days: 91,
    }).success,
    false,
  );
  assert.throws(() =>
    contracts.pageSchema(contracts.FleetVehicleSchema).parse({
      items: Array(201).fill(fixtures.data.vehicles[0]),
      next_cursor: null,
    }),
  );
});
// Bindings whose route has landed in openapi.json but whose adapter still speaks the proposed shape. Each screen's
// owner removes its key when the adapter moves to the generated types and the binding is marked confirmed.
const landedNotReconciled = new Set(["vehicles", "reports"]);
test("operation bindings agree with the routes in openapi.json", () => {
  const normalize = (value) => value.replace(/\{[^}]+\}/g, "{}");
  const served = (operation) =>
    contracts.apiRoutes.some(
      (route) =>
        route.method === operation.method && normalize(route.path) === normalize(operation.path),
    );
  for (const operation of contracts.operations) {
    if (operation.confirmed) {
      assert.ok(served(operation), `${operation.key} is confirmed but the API does not serve it`);
    } else if (landedNotReconciled.has(operation.key)) {
      assert.ok(
        served(operation),
        `${operation.key} is listed as landed but the API does not serve it`,
      );
    } else {
      assert.ok(
        !served(operation),
        `${operation.key} has landed in openapi.json: reconcile its adapter and mark it confirmed`,
      );
    }
  }
  assert.throws(() =>
    contracts.operationPath("jobCheckBegin", {
      jobId: fixtures.data.jobs[0].id,
      kind: "../../activate",
    }),
  );
  assert.equal(
    contracts.matchOperation("POST", "/jobs/------------------------------------/activate"),
    undefined,
  );
  assert.throws(() =>
    contracts.operationPath("jobIdentifyReply", {
      jobId: fixtures.data.jobs[0].id,
      commandId: "1/../../scan",
    }),
  );
});
test("proxy query and mutation contracts reject mass assignment and unbounded requests", () => {
  const vehicles = contracts.operations.find((value) => value.key === "vehicles");
  assert.equal(
    contracts.validateOperationQuery(vehicles, {
      limit: "25",
    }).limit,
    25,
  );
  assert.throws(() =>
    contracts.validateOperationQuery(vehicles, {
      limit: "100000",
    }),
  );
  assert.throws(() =>
    contracts.validateOperationQuery(vehicles, {
      tenant_id: fixtures.actors.owner.tenant_id,
    }),
  );
  const cash = contracts.operations.find((value) => value.key === "cashHandin");
  const body = {
    amount_cents: 12300,
    note: null,
    version: null,
  };
  assert.deepEqual(contracts.validateMutationBody(cash, body), body);
  assert.throws(() =>
    contracts.validateMutationBody(cash, {
      ...body,
      by_user: fixtures.actors.owner.user_id,
    }),
  );
  assert.throws(() =>
    contracts.validateMutationBody(cash, {
      ...body,
      amount_cents: 1.1,
    }),
  );
});
test("every owner and office read adapter accepts schema-valid sample responses", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const office = createOfficeServices(createDemoTransport("office"));
  const reads = [
    owner.fleet.list({}),
    owner.positions.latest(),
    owner.positions.zones(),
    owner.positions.mapStyle(),
    owner.trips.list("2026-10-27", {}),
    owner.trips.live(),
    owner.alerts.list({}),
    owner.reports.list({
      days: 7,
    }),
    owner.payments.list({}),
    owner.unmatched.list(),
    owner.members.list(),
    owner.identity.sessions(),
    owner.identity.me(),
    office.customers.list({}),
    office.packages.list({}),
    office.devices.list({}),
    office.jobs.list({}),
    office.install.requests(),
    office.install.technicians(),
    office.identity.staff(),
    office.audit.list({}),
    createTelemetryGateway(createDemoTransport("owner")).latest(),
  ];
  const results = await Promise.all(reads);
  for (const [index, result] of results.entries()) {
    assert.ok(result, `Read adapter ${index}`);
  }
});
test("search and pagination return distinct bounded pages", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const first = await owner.trips.list("2026-10-27", {
    limit: 3,
  });
  assert.equal(first.items.length, 3);
  assert.ok(first.next_cursor);
  const second = await owner.trips.list("2026-10-27", {
    limit: 3,
    cursor: first.next_cursor,
  });
  assert.equal(second.items.length, 3);
  assert.equal(
    first.items.some((a) => second.items.some((b) => a.id === b.id)),
    false,
  );
  const search = await owner.fleet.list({
    q: fixtures.data.vehicles[0].plate,
  });
  assert.equal(search.items.length, 1);
});
test("auxiliary tables pass their page cursor through to the API", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const office = createOfficeServices(createDemoTransport("office"));
  for (const read of [
    owner.members.list,
    owner.unmatched.list,
    office.identity.staff,
    office.install.technicians,
    office.install.requests,
  ]) {
    const first = await read({
      limit: 1,
    });
    if (!first.next_cursor) {
      continue;
    }
    const next = await read({
      limit: 1,
      cursor: first.next_cursor,
    });
    assert.equal(first.items.length, 1);
    assert.notDeepEqual(first.items, next.items);
  }
});
test("a long period charts one bar a month, absent only when every day in it is", () => {
  const days = (from, count, taken_cents) =>
    Array.from({ length: count }, (_, index) => ({
      day: new Date(Date.parse(from) + index * 86_400_000).toISOString().slice(0, 10),
      taken_cents,
    }));
  const short = takingsBars(days("2026-09-16", 92, 100));
  assert.equal(short.unit, "day");
  assert.equal(short.bars.length, 92);
  assert.deepEqual(short.bars[0], { key: "2026-09-16", label: "09-16", amount: 100 });
  const long = takingsBars([
    ...days("2026-08-01", 31, null),
    ...days("2026-09-01", 1, null),
    ...days("2026-09-02", 29, 100),
    ...days("2026-10-01", 40, 0),
  ]);
  assert.equal(long.unit, "month");
  assert.deepEqual(
    long.bars.map(({ key, amount }) => [key, amount]),
    [
      ["2026-08", null],
      ["2026-09", 2900],
      ["2026-10", 0],
      ["2026-11", 0],
    ],
  );
});
test("sample reports fill every day asked for, from the first sample day to today", async () => {
  const now = Date.parse("2026-12-16T09:00:00Z");
  const { reports } = createOwnerServices(createDemoTransport("owner", () => now));
  const { reports_from: first } = await reports.firstDays();
  const shown = async (params) => (await reports.list(params)).items.map((row) => row.day);
  assert.deepEqual(await shown({ days: 2 }), ["2026-12-15", "2026-12-16"]);
  assert.deepEqual(await shown({ days: 1, to: "2026-11-30" }), ["2026-11-30"]);
  const all = await shown({ days: 3660 });
  assert.equal(all[0], first);
  assert.equal(all.at(-1), "2026-12-16");
  assert.equal(new Set(all).size, all.length);
  const vehicles = await reports.vehicles({ days: 1, to: "2026-11-30" });
  assert.ok(vehicles.items.length > 0);
  assert.ok(vehicles.items.every((row) => row.day === "2026-11-30"));
});
test("90-day chart bars remain visible and unavailable money differs from zero", () => {
  const layout = takingsGeometry(Array(90).fill(100));
  assert.equal(layout.bars.length, 90);
  for (const bar of layout.bars) {
    assert.ok(bar.x >= 45 && bar.x + bar.width <= 615);
    assert.ok(bar.width > 0 && bar.height >= 0);
  }
  const signed = takingsGeometry([null, 0, -100, 200]);
  assert.equal(signed.bars[0].height, null);
  assert.equal(signed.bars[1].height, 0);
  assert.ok(signed.bars[2].height > 0);
  assert.ok(signed.bars[3].height > 0);
});
test("UI telemetry strips arbitrary fields and cannot interrupt business work", () => {
  let observed;
  createUiRecorder((value) => {
    observed = value;
  })({
    name: "api_failure",
    area: "owner",
    status: 503,
    duration_ms: 14,
    phone: "+254712345678",
    token: tokenPair.access_token,
    route: "/customers/private",
  });
  assert.deepEqual(observed, {
    name: "api_failure",
    area: "owner",
    status: 503,
    duration_ms: 14,
  });
  assert.equal(Object.isFrozen(observed), true);
  assert.doesNotThrow(() =>
    createUiRecorder(() => {
      throw new Error("Sink unavailable");
    })({
      name: "page_load",
      area: "office",
    }),
  );
});
test("cash edits preserve cents, require the current version and isolate operating days", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const vehicle = fixtures.data.vehicles[1];
  const input = {
    vehicleId: vehicle.id,
    day: "2026-10-27",
    amountCents: 12345,
    note: "Cash received",
    version: null,
  };
  assert.equal(await owner.cash.current(vehicle.id, input.day), null);
  const saved = await owner.paymentCommands.recordCash(input);
  assert.equal(saved.amount_cents, 12345);
  assert.equal(saved.plate, vehicle.plate);
  await assert.rejects(owner.paymentCommands.recordCash(input), (error) => error.status === 409);
  const next = await owner.paymentCommands.recordCash({
    ...input,
    amountCents: 12400,
    version: saved.version,
  });
  assert.equal(next.version, saved.version + 1);
  assert.equal((await owner.cash.current(vehicle.id, input.day)).amount_cents, 12400);
  assert.equal(await owner.cash.current(vehicle.id, "2026-10-28"), null);
  assert.equal(
    (
      await owner.paymentCommands.recordCash({
        ...input,
        day: "2026-10-28",
      })
    ).version,
    1,
  );
});
test("a trip reads by id and a hand assignment leaves the unmatched list with its trip", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const trip = fixtures.data.trips[0];
  assert.equal((await owner.trips.get(trip.id)).plate, trip.plate);
  await assert.rejects(
    owner.trips.get("00000000-0000-4000-8000-0000000009ff"),
    (error) => error.status === 404,
  );
  assert.throws(() => owner.trips.get("../payments/unmatched"));
  const [payment] = (await owner.unmatched.list()).items;
  assert.throws(() =>
    owner.paymentCommands.assign({ paymentId: payment.id, tripId: trip.id, reason: "  " }),
  );
  const assigned = await owner.paymentCommands.assign({
    paymentId: payment.id,
    tripId: trip.id,
    reason: "Conductor confirmed the passenger",
  });
  assert.equal(assigned.state, "assigned");
  assert.equal(assigned.trip_id, trip.id);
  assert.ok(!(await owner.unmatched.list()).items.some((item) => item.id === payment.id));
  await assert.rejects(
    owner.paymentCommands.assign({ paymentId: payment.id, tripId: trip.id, reason: "Again" }),
    (error) => error.status === 404,
  );
});
test("office onboards an owner, then their fleet, and the strict bodies refuse anything else", async () => {
  const office = createOfficeServices(createDemoTransport("office"));
  assert.throws(() =>
    office.userCommands.createOwner({ name: " ", phone: "0712000111", email: null }),
  );
  const owner = await office.userCommands.createOwner({
    name: "  Wanjiru Kamau ",
    phone: "0712 000 111",
    email: null,
  });
  assert.equal(owner.kind, "owner_user");
  assert.equal(owner.phone, "+254712000111");
  assert.equal(owner.name, "Wanjiru Kamau");
  await assert.rejects(
    office.userCommands.createOwner({ name: "Again", phone: "+254712000111", email: null }),
    (error) => error.status === 409 && error.code === "phone_in_use",
  );
  assert.ok((await office.identity.owners({ q: "Wanjiru" })).items.some((u) => u.id === owner.id));
  assert.equal((await office.identity.user(owner.id)).phone, owner.phone);
  assert.throws(() => office.identity.user("../fleets"));
  assert.throws(() =>
    office.fleetCommands.create({ kind: "matatu", name: "Line 9", ownerUserId: owner.id }),
  );
  const fleet = await office.fleetCommands.create({
    kind: "sacco",
    name: " Githurai Line ",
    ownerUserId: owner.id,
  });
  assert.equal(fleet.owner_user_id, owner.id);
  assert.equal(fleet.name, "Githurai Line");
  assert.equal((await office.customers.get(fleet.id)).status, "active");
  await office.fleetCommands.setStatus(fleet.id, "suspended");
  assert.equal((await office.customers.get(fleet.id)).status, "suspended");
  await assert.rejects(
    office.fleetCommands.create({
      kind: "group",
      name: "Nobody's",
      ownerUserId: "00000000-0000-4000-8000-0000000009ff",
    }),
    (error) => error.status === 404 && error.code === "user_unknown",
  );
  const create = contracts.operations.find((item) => item.key === "createUser");
  assert.ok(create.confirmed);
  assert.throws(() =>
    contracts.validateMutationBody(create, {
      kind: "owner_user",
      name: "X",
      role: "super",
      is_admin: true,
    }),
  );
  for (const key of ["createCustomer", "customer", "customerStatus", "user", "userStatus"]) {
    assert.ok(contracts.isOperationAvailable(key), key);
  }
});
test("acknowledgements and session revocations are visible on the next read", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const alert = (await owner.alerts.list({})).items.find((value) => value.status === "open");
  assert.ok(alert);
  await owner.alertCommands.acknowledge(alert.id);
  assert.equal(
    (await owner.alerts.list({})).items.find((value) => value.id === alert.id).status,
    "acknowledged",
  );
  const sessions = await owner.identity.sessions();
  await owner.identity.revoke(sessions.items[0].session_id);
  assert.equal((await owner.identity.sessions()).items.length, sessions.items.length - 1);
});
test("activation requires this job's four checks and before/after evidence", async () => {
  const http = createDemoTransport("technician");
  const operations = createInstallOperations(http);
  const [job, other] = fixtures.data.jobs;
  await operations.scan(job.id, "864123456789012");
  await assert.rejects(operations.activate(job.id), (error) => error.code === "checks_incomplete");
  for (const kind of ["power", "ignition", "gps", "sim"]) {
    assert.equal((await operations.beginCheck(job.id, kind)).kind, kind);
    const phone = kind === "gps" ? { lat: -1.29, lon: 36.82, accuracy_m: 8 } : undefined;
    assert.equal((await operations.runCheck(job.id, kind, phone)).recorded, true);
  }
  assert.equal(
    (await operations.checks(other.id)).items.some((value) => value.result === "pass"),
    false,
  );
  await assert.rejects(operations.activate(job.id), (error) => error.code === "photos_missing");
  await operations.uploadPhoto(job.id, new FormData(), "before");
  await assert.rejects(operations.activate(job.id), (error) => error.code === "photos_missing");
  await operations.uploadPhoto(job.id, new FormData(), "after");
  assert.equal((await operations.photos(job.id)).items.length, 2);
  assert.equal((await operations.photos(other.id)).items.length, 0);
  assert.equal((await operations.activate(job.id)).status, "live");
  assert.equal((await operations.get(job.id)).status, "live");
  assert.equal((await operations.activate(job.id)).status, "live");
});
test("a historical pass cannot hide a newer failed installation check", () => {
  const jobId = fixtures.data.jobs[0].id;
  const checks = fixtures.data.jobChecks
    .filter((check) => check.job_id === jobId)
    .map((check) =>
      contracts.JobCheckOutSchema.parse({
        ...check,
        result: "pass",
        at: "2026-10-27T08:00:00Z",
      }),
    );
  assert.equal(Object.hasOwn(checks[0], "job_id"), false);
  const photos = ["before", "after"].map((kind) => ({
    job_id: jobId,
    kind,
  }));
  assert.equal(installationReadiness(jobId, checks, photos).ready, true);
  checks.unshift({
    ...checks[0],
    result: "fail",
    at: "2026-10-27T08:01:00Z",
  });
  const readiness = installationReadiness(jobId, checks, photos);
  assert.equal(readiness.latest.get("power").result, "fail");
  assert.equal(readiness.ready, false);
});
test("free-form audit and check details keep every key the API sends", () => {
  const entry = contracts.AuditEntryOutSchema.parse({
    actor: null,
    at: "2026-11-02T08:00:00Z",
    id: 1,
    meta: { expected_iccid: "8925400000000000001", nested: { n: 2 } },
    tenant: null,
    what: "device.quarantine_cleared",
  });
  assert.deepEqual(entry.meta, { expected_iccid: "8925400000000000001", nested: { n: 2 } });
  const run = contracts.CheckRunOutSchema.parse({
    ends_at: null,
    kind: "power",
    reason: "",
    recorded: true,
    result: "pass",
    started_at: "2026-11-02T08:00:00Z",
    value: { volts: 12.4 },
  });
  assert.equal(run.value.volts, 12.4);
});
test("invalid login input and unenrolled mobile login never consume an OTP request", async () => {
  let calls = 0;
  const auth = new AuthApi({
    request: async () => {
      calls += 1;
      assert.fail("Input should be rejected locally");
    },
  });
  assert.throws(() => auth.sendOtp("not-an-email", "owner"));
  assert.throws(() => auth.sendOtp("owner@example.invalid", "office"));
  assert.throws(() => auth.verifyOtp("owner@example.invalid", "123", "web", "owner"));
  assert.throws(() => auth.verifyOtp("owner@example.invalid", "123456", "mobile", "owner"));
  assert.throws(() => auth.completeStaffLogin("not-a-pending-token", "123456"));
  assert.throws(() => auth.startStaffLogin("staff@example.invalid", "x".repeat(129)));
  assert.equal(calls, 0);
});
test("mobile OTP requests send enrolled credentials without client-defined identity fields", async () => {
  let captured;
  const auth = new AuthApi({
    request: async (route, decoder, request) => {
      captured = {
        route,
        ...request,
      };

      return decoder.parse(tokenPair);
    },
  });
  const device = {
    device_id: "00000000-0000-4000-8000-000000000900",
    device_secret: `rada_ds_${"c".repeat(43)}`,
  };
  await auth.verifyOtp("owner@example.invalid", "123456", "mobile", "fundi", device);
  assert.equal(captured.route, "/auth/otp/verify");
  assert.deepEqual(captured.body, {
    email: "owner@example.invalid",
    code: "123456",
    client: "mobile",
    app: "fundi",
    trusted: false,
    ...device,
  });
});
test("real session schemas reject corrupt secrets and a storage failure clears prior access", async () => {
  let value = {
    version: 1,
    pair: {
      ...tokenPair,
      refresh_token: "bad",
    },
    accessExpiresAt: 999999,
  };
  let failWrites = false;
  const vault = {
    read: async () => value,
    write: async (next) => {
      if (failWrites) {
        throw new Error("Secure storage failed");
      }
      value = next;
    },
    clear: async () => {
      value = null;
    },
  };
  const manager = new SessionManager(
    vault,
    {
      request: async () => assert.fail("Must not call the network"),
    },
    {
      pair: contracts.TokenPairSchema,
      session: contracts.SessionTokensSchema,
    },
    () => 1000,
  );
  await assert.rejects(manager.headers(), (error) => error.status === 401);
  assert.equal(value, null);
  await manager.accept(tokenPair);
  failWrites = true;
  await assert.rejects(
    manager.accept(tokenPair),
    (error) => error.code === "session_storage_failed",
  );
  assert.equal(value, null);
});
test("access scope changes invalidate native screen keys", () => {
  const actor = demoActor("owner");
  const key = nativeScopeKey(actor);
  for (const changed of [
    {
      ...actor,
      permissions: [],
    },
    {
      ...actor,
      tenant_id: null,
    },
    {
      ...actor,
      memberships: actor.memberships.map((membership) => ({
        ...membership,
        vehicle_scope: [],
      })),
    },
  ]) {
    assert.notEqual(nativeScopeKey(changed), key);
  }
});
test("native restoration rejects enrollment/staff sessions, missing devices and pending logout", () => {
  const session = contracts.SessionTokensSchema.parse({
    version: 1,
    pair: tokenPair,
    accessExpiresAt: 999999,
  });
  const device = contracts.DeviceCredentialsSchema.parse({
    email: "owner@example.invalid",
    device_id: "00000000-0000-4000-8000-000000000900",
    device_secret: `rada_ds_${"c".repeat(43)}`,
    status: "active",
  });
  assert.equal(canRestoreNativeSession(session, device), true);
  assert.equal(canRestoreNativeSession(session, null), false);
  assert.equal(canRestoreNativeSession({ ...session, locked: true }, device), false);
  for (const kind of ["web", "staff"]) {
    assert.equal(
      canRestoreNativeSession({ ...session, pair: { ...session.pair, kind } }, device),
      false,
    );
  }
});

test("a phone still waiting is kept and says so; a locked or unknown one is forgotten so it can register again", async () => {
  const { ApiError } = await load("packages/api-client/src/index.ts");
  const waiting = new ApiError(401, "phone_pending", "req-1");
  assert.equal(forgetsDevice(waiting), false);
  assert.match(waiting.message, /waiting for approval from the Rada office/);
  assert.match(waiting.message, /request a new code and sign in/);
  const locked = new ApiError(401, "phone_locked", "req-2");
  assert.equal(forgetsDevice(locked), true);
  assert.match(locked.message, /the Rada office declined it/);
  assert.match(locked.message, /another phone was approved/);
  assert.match(locked.message, /Request a new code to register this phone again/);
  assert.doesNotMatch(locked.message, /waiting/);
  const unknown = new ApiError(401, "invalid_device", "req-3");
  assert.equal(forgetsDevice(unknown), true);
  assert.match(unknown.message, /did not recognise this phone/);
  for (const kept of [
    new ApiError(401, "invalid_code"),
    new ApiError(429, "too_many_attempts"),
    new ApiError(503, "unavailable"),
    new Error("offline"),
    null,
  ]) {
    assert.equal(forgetsDevice(kept), false);
  }
});

test("a staff-only account at the owner app is sent to the office site, not told to check its code", async () => {
  const { ApiError } = await load("packages/api-client/src/index.ts");
  const staff = new ApiError(403, "staff_account", "req-1");
  assert.match(staff.message, /Rada staff account/);
  assert.match(staff.message, /office site/);
  assert.doesNotMatch(staff.message, /Check your entries|permission/);
  assert.equal(forgetsDevice(staff), false);
});

test("office phone auto-approve checks the technician id and the date before transport", async () => {
  const calls = [];
  const user = "00000000-0000-4000-8000-000000000903";
  const until = "2030-06-30T23:59:59+03:00";
  const switched = { user_id: user, until, set_at: "2026-11-25T09:00:00Z" };
  const answers = {
    GET: { items: [{ ...switched, name: "Wanjiru", phone: null }] },
    PUT: switched,
    DELETE: undefined,
  };
  const office = createOfficeServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(answers[request.method ?? "GET"]);
    },
  });
  const listed = await office.phones.autoApprovals();
  assert.equal(listed.items[0].name, "Wanjiru");
  assert.deepEqual(calls.at(-1), { path: "/staff/technician-phones/auto-approvals", request: {} });
  assert.deepEqual(await office.phones.autoApprove(user, until), switched);
  assert.deepEqual(calls.at(-1), {
    path: `/staff/technician-phones/${user}/auto-approve`,
    request: { method: "PUT", body: { until } },
  });
  assert.equal(await office.phones.stopAutoApprove(user), undefined);
  assert.deepEqual(calls.at(-1), {
    path: `/staff/technician-phones/${user}/auto-approve`,
    request: { method: "DELETE" },
  });
  for (const [who, when] of [
    ["not-a-uuid", until],
    ["../pending", until],
    [user, "tomorrow"],
  ]) {
    assert.throws(() => office.phones.autoApprove(who, when));
  }
  assert.throws(() => office.phones.stopAutoApprove("../pending"));
  assert.equal(calls.length, 3);
  for (const key of ["phoneAutoApprovals", "phoneAutoApprove", "phoneAutoApproveClear"]) {
    assert.ok(contracts.isOperationAvailable(key));
  }
});

test("office phone approvals check both ids before transport and send only the technician", async () => {
  const calls = [];
  const answer = {
    changed: true,
    sms: "provider_unavailable",
    phone: {
      device_id: "00000000-0000-4000-8000-000000000902",
      user_id: "00000000-0000-4000-8000-000000000903",
      name: "Rada on Android",
      platform: "android",
      status: "active",
      created_at: "2026-11-22T08:00:00Z",
      approved_at: "2026-11-22T09:00:00Z",
    },
  };
  const office = createOfficeServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(path.endsWith("/pending") ? { items: [], total: 0 } : answer);
    },
  });
  assert.deepEqual(await office.phones.pending(), { items: [], total: 0 });
  const approved = await office.phones.approve(
    "00000000-0000-4000-8000-000000000903",
    "00000000-0000-4000-8000-000000000902",
  );
  assert.equal(approved.changed, true);
  assert.equal(approved.sms, "provider_unavailable");
  const silent = { ...answer, sms: undefined };
  assert.equal(
    contracts.PhoneApprovedOutSchema.safeParse(silent).success,
    false,
    "an answer must say how the SMS went",
  );
  assert.deepEqual(calls.at(-1), {
    path: "/staff/technician-phones/00000000-0000-4000-8000-000000000902/approve",
    request: { method: "POST", body: { user_id: "00000000-0000-4000-8000-000000000903" } },
  });
  for (const [user, device] of [
    ["not-a-uuid", "00000000-0000-4000-8000-000000000902"],
    ["00000000-0000-4000-8000-000000000903", "../pending"],
  ]) {
    assert.throws(() => office.phones.approve(user, device));
  }
  assert.equal(calls.length, 2);
  assert.ok(contracts.isOperationAvailable("pendingPhones"));
  assert.ok(contracts.isOperationAvailable("phoneApprove"));
});

test("office phone declines check both ids, and the waiting count is shared without names", async () => {
  const calls = [];
  const user = "00000000-0000-4000-8000-000000000903";
  const device = "00000000-0000-4000-8000-000000000902";
  const declined = {
    changed: true,
    phone: {
      device_id: device,
      user_id: user,
      name: "Rada on Android",
      platform: "android",
      status: "locked",
      created_at: "2026-11-22T08:00:00Z",
      approved_at: null,
    },
  };
  let waiting = 2;
  const office = createOfficeServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(path.endsWith("/pending/count") ? { total: waiting } : declined);
    },
  });
  const seen = [];
  office.waitingPhones.subscribe(() => seen.push(office.waitingPhones.total()));
  await office.waitingPhones.refresh();
  await office.waitingPhones.refresh();
  assert.deepEqual(seen, [2], "an unchanged count tells nobody");
  assert.deepEqual(calls.at(-1), { path: "/staff/technician-phones/pending/count", request: {} });

  const result = await office.phones.decline(user, device);
  assert.equal(result.changed, true);
  assert.equal(result.phone.status, "locked");
  assert.deepEqual(calls.at(-1), {
    path: `/staff/technician-phones/${device}/decline`,
    request: { method: "POST", body: { user_id: user } },
  });
  waiting = 1;
  await office.waitingPhones.refresh();
  assert.deepEqual(seen, [2, 1]);

  const made = calls.length;
  for (const [who, phone] of [
    ["not-a-uuid", device],
    [user, "../pending"],
  ]) {
    assert.throws(() => office.phones.decline(who, phone));
  }
  assert.equal(calls.length, made);
  assert.equal(
    contracts.PhoneDecisionInSchema.safeParse({ user_id: user, status: "active" }).success,
    false,
    "a decision names only the technician",
  );
  assert.equal(contracts.PendingCountOutSchema.safeParse({}).success, false);
  assert.ok(contracts.isOperationAvailable("pendingPhoneCount"));
  assert.ok(contracts.isOperationAvailable("phoneDecline"));
});

test("confirmed list adapters consume real HTTP projections and do not invent pagination", async () => {
  const calls = [];
  const vehicle = { ...fixtures.data.vehicles[0] };
  delete vehicle.tenant_id;
  const transport = {
    async request(path, decoder, options = {}) {
      calls.push({ path, options });
      const bodies = {
        "/fleet/vehicles": { items: [vehicle], total: 31 },
        "/reports/fleet-days": { items: fixtures.data.reports.slice(-7).reverse() },
        "/team/members": { items: fixtures.data.members },
        "/staff/fleets": { items: fixtures.data.customers, total: fixtures.data.customers.length },
        "/staff/devices": { items: fixtures.data.devices, total: fixtures.data.devices.length },
        "/staff/jobs": { items: fixtures.data.jobs, total: 40 },
        "/payments/hesabu": { day: "2026-10-27", items: fixtures.data.hesabu, total: 41 },
        "/payments/unmatched": { items: fixtures.data.unmatched, total: 42 },
      };
      assert.ok(Object.hasOwn(bodies, path), `Unexpected read ${path}`);

      return decoder.parse(bodies[path]);
    },
  };
  const owner = createOwnerServices(transport);
  const office = createOfficeServices(transport);
  const fleet = await owner.fleet.list({ limit: 25, q: vehicle.plate });
  assert.equal(fleet.next_cursor, null);
  assert.equal(fleet.total, 31);
  assert.equal(Object.hasOwn(fleet.items[0], "tenant_id"), false);
  assert.deepEqual(calls[0].options.query, { limit: 25, q: vehicle.plate });
  await owner.fleet.list({ limit: 25, offset: 25 });
  assert.deepEqual(calls[1].options.query, { limit: 25, offset: 25 });
  calls.splice(1, 1);
  const reports = await owner.reports.list({ days: 7 });
  assert.deepEqual(calls[1].options.query, { days: 7 });
  assert.deepEqual(
    reports.items.map((row) => row.day),
    reports.items.map((row) => row.day).sort(),
  );
  const members = await owner.members.list();
  assert.ok(members.items[0].since);
  assert.equal(members.bounded, undefined, "the whole team came back, so nothing was cut off");
  assert.equal(Object.hasOwn(members.items[0], "version"), false);
  const customers = await office.customers.list();
  assert.ok(customers.items[0].owner_user_id);
  assert.equal(Object.hasOwn(customers.items[0], "vehicle_count"), false);
  const devices = await office.devices.list({ q: "352093" });
  assert.equal(devices.next_cursor, null);
  assert.deepEqual(calls.at(-1).options.query, { limit: 100, q: "352093" });
  assert.equal(devices.total, fixtures.data.devices.length);
  await office.devices.list({ limit: 25, offset: 50, status: "stock" });
  assert.deepEqual(calls.at(-1).options.query, { limit: 25, offset: 50, status: "stock" });
  const jobs = await office.jobs.list({ limit: 25, offset: 25, q: "KDA" });
  assert.equal(jobs.total, 40);
  assert.deepEqual(calls.at(-1).options.query, { limit: 25, offset: 25, q: "KDA" });
  const takings = await owner.payments.list({ limit: 25, offset: 25, q: "KDA" });
  assert.deepEqual([takings.day, takings.total], ["2026-10-27", 41]);
  assert.deepEqual(calls.at(-1).options.query, { limit: 25, offset: 25, q: "KDA" });
  const unmatched = await owner.unmatched.list({ limit: 25, offset: 25, q: "QGH" });
  assert.equal(unmatched.total, 42);
  assert.deepEqual(calls.at(-1).options.query, { limit: 25, offset: 25, q: "QGH" });
});

test("the zones adapter reads the published set whole and sends no paging", async () => {
  const calls = [];
  const zone = {
    id: "00000000-0000-4000-8000-000000000300",
    name: "CBD",
    lat: -1.286,
    lon: 36.817,
    aliases: [],
    radius_m: 250,
    main: true,
  };
  const transport = {
    async request(path, decoder, options = {}) {
      calls.push({ path, options });

      return decoder.parse({
        zone_set: {
          id: "00000000-0000-4000-8000-000000000350",
          version: 2,
          published_at: "2026-10-28T09:00:00Z",
          zones: 1,
        },
        items: [zone],
      });
    },
  };
  const zones = await createOwnerServices(transport).positions.zones();
  assert.equal(calls[0].path, "/fleet/zones");
  assert.equal(Object.hasOwn(calls[0].options, "query"), false);
  assert.equal(zones.zone_set.version, 2);
  assert.equal(zones.items[0].main, true);
  const operation = contracts.operations.find((row) => row.key === "zones");
  assert.equal(operation.confirmed, true);
  assert.deepEqual(contracts.validateOperationQuery(operation, {}), {});
  assert.throws(() => contracts.validateOperationQuery(operation, { limit: "50" }));
  assert.ok(contracts.ZonesOutSchema.parse({ zone_set: null, items: Array(200).fill(zone) }));
  assert.throws(() =>
    contracts.ZonesOutSchema.parse({ zone_set: null, items: Array(201).fill(zone) }),
  );
});

test("confirmed query gates enforce each endpoint's real filters and maximum period", () => {
  const reports = contracts.operations.find((row) => row.key === "reports");
  assert.deepEqual(contracts.validateOperationQuery(reports, { days: "31" }), { days: 31 });
  assert.throws(() => contracts.validateOperationQuery(reports, { days: "3661" }));
  assert.throws(() => contracts.validateOperationQuery(reports, { cursor: "invented" }));
  const vehicles = contracts.operations.find((row) => row.key === "vehicles");
  assert.throws(() => contracts.validateOperationQuery(vehicles, { q: "x".repeat(17) }));
  assert.throws(() => contracts.validateOperationQuery(vehicles, { status: "invented" }));
  assert.throws(() =>
    contracts.validateOperationQuery(vehicles, { tenant_id: fixtures.actors.owner.tenant_id }),
  );
  const inventory = contracts.operations.find((row) => row.key === "devices");
  assert.deepEqual(contracts.validateOperationQuery(inventory, { online: "true", limit: "10" }), {
    online: true,
    limit: 10,
  });
  assert.equal(
    contracts.operationPath("deviceCommands", { imei: "352093089634510" }),
    "/staff/devices/352093089634510/commands",
  );
  assert.throws(() => contracts.operationPath("deviceCommands", { imei: "../../me" }));
});

test("vehicle report pagination preserves the operating-day anchor and backend cursor", async () => {
  let captured;
  const services = createOwnerServices({
    async request(path, decoder, options) {
      captured = { path, options };

      return decoder.parse({ items: fixtures.data.vehicleDays, after_plate: "KDA 431B" });
    },
  });
  const page = await services.reports.vehicles({
    to: "2026-10-27",
    days: 7,
    afterPlate: "KAA 100A",
  });
  assert.deepEqual(captured, {
    path: "/reports/vehicle-days",
    options: { query: { to: "2026-10-27", days: 7, limit: 25, after_plate: "KAA 100A" } },
  });
  assert.equal(page.after_plate, "KDA 431B");
});

test("a step-up code sent to an on-screen phone reaches the owner screen, and a bad one is refused", async () => {
  let answer = { status: "sent_if_registered", code: "048213" };
  const owner = createOwnerServices({
    async request(path, decoder, options) {
      assert.equal(path, "/auth/step-up/send");
      assert.deepEqual(options, { method: "POST", body: {} });

      return decoder.parse(answer);
    },
  });
  assert.equal((await owner.identity.stepUpSend()).code, "048213");
  answer = { status: "sent_if_registered" };
  assert.equal((await owner.identity.stepUpSend()).code, undefined);
  answer = { status: "sent_if_registered", code: "04821" };
  await assert.rejects(owner.identity.stepUpSend());
});

test("one end date reaches the fleet-days chart, the vehicle report and the trip export", async () => {
  const queries = {};
  const services = createOwnerServices({
    async request(path, decoder, options) {
      queries[path] = options.query;
      const bodies = {
        "/reports/fleet-days": { items: [] },
        "/reports/vehicle-days": { items: [], after_plate: null },
        "/reports/trips.csv": "trip_id\n",
      };

      return decoder.parse(bodies[path]);
    },
  });
  const period = { to: "2026-10-20", days: 7 };
  await services.reports.list(period);
  await services.reports.vehicles(period);
  const file = await services.reports.exportTrips(period);
  assert.deepEqual(queries["/reports/fleet-days"], period);
  assert.deepEqual(queries["/reports/vehicle-days"], { ...period, limit: 25 });
  assert.deepEqual(queries["/reports/trips.csv"], period);
  assert.equal(file.filename, "trips-2026-10-20-7d.csv");
});

test("served alert contracts hide internal fields and refuse client-defined state", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const alerts = await owner.alerts.list({ limit: 2, status: "open" });
  assert.equal(alerts.items.length, 2);
  assert.ok(alerts.next_cursor);
  for (const row of alerts.items) {
    assert.equal(Object.hasOwn(row, "payload"), false);
    assert.equal(Object.hasOwn(row, "tenant_id"), false);
  }
  const acknowledge = contracts.operations.find(
    (operation) => operation.key === "acknowledgeAlert",
  );
  assert.equal(acknowledge.confirmed, true);
  assert.deepEqual(contracts.validateMutationBody(acknowledge, {}), {});
  assert.throws(() => contracts.validateMutationBody(acknowledge, { status: "resolved" }));
  const list = contracts.operations.find((operation) => operation.key === "alerts");
  assert.equal(list.confirmed, true);
  assert.throws(() => contracts.validateOperationQuery(list, { limit: "101" }));
  assert.throws(() => contracts.validateOperationQuery(list, { q: "unsupported" }));
});

const position = (overrides = {}) => ({
  angle: null,
  ignition: true,
  lat: -1.286,
  lon: 36.817,
  moving: true,
  online: true,
  plate: "KDA 482Q",
  quarantined: false,
  received_at: "2026-10-27T07:42:00Z",
  speed: 42,
  stale: false,
  time: "2026-10-27T07:42:00Z",
  vehicle_id: "00000000-0000-4000-8000-000000000010",
  zone_name: "CBD",
  ...overrides,
});
const metres = ([lon1, lat1], [lon2, lat2]) => {
  const rad = Math.PI / 180;
  const a =
    Math.sin(((lat2 - lat1) * rad) / 2) ** 2 +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lon2 - lon1) * rad) / 2) ** 2;

  return 2 * 6_371_008.8 * Math.asin(Math.sqrt(a));
};

test("live map markers: unverified beats stale, stale beats moving, and off-earth fixes are dropped", () => {
  assert.equal(markerState(position({ quarantined: true, stale: true })), "unverified");
  assert.equal(markerState(position({ stale: true })), "stale");
  assert.equal(markerState(position({ online: false })), "stale");
  assert.equal(markerState(position()), "moving");
  assert.equal(markerState(position({ moving: false })), "stopped");
  const markers = markerFeatures([
    position(),
    position({ vehicle_id: "b", lat: null }),
    position({ vehicle_id: "c", lat: 91 }),
    position({ vehicle_id: "d", lon: -181 }),
    position({ vehicle_id: "e", lat: Number.NaN }),
  ]);
  assert.deepEqual(
    markers.features.map((item) => item.geometry.coordinates),
    [[36.817, -1.286]],
  );
  assert.deepEqual(markers.features[0].properties, {
    vehicle_id: "00000000-0000-4000-8000-000000000010",
    plate: "KDA 482Q",
    state: "moving",
  });
});

test("live map popups carry the zone as text and never markup", () => {
  assert.deepEqual(popupLines(position()), ["KDA 482Q", "Moving", "CBD", "42 km/h"]);
  assert.deepEqual(popupLines(position({ zone_name: null, moving: false })), [
    "KDA 482Q",
    "Stopped",
    "Outside named zones",
  ]);
  const hostile = '<img src=x onerror="alert(1)">';
  assert.equal(popupLines(position({ plate: hostile, zone_name: hostile }))[0], hostile);
  const source = fs.readFileSync(path.join(root, "packages/ui-web/src/live-map.tsx"), "utf8");
  assert.match(source, /setDOMContent\(popupContent\(/);
  assert.match(source, /textContent = line/);
  assert.doesNotMatch(
    source,
    /setHTML|innerHTML|outerHTML|insertAdjacentHTML|dangerouslySetInnerHTML/,
  );
});

test("zone circles are true-metre rings, closed, and wrap at the antimeridian", () => {
  const ring = zoneRing(-1.286, 36.817, 250);
  assert.equal(ring.length, 65);
  assert.deepEqual(ring.at(-1), ring[0]);
  for (const point of ring) {
    assert.ok(Math.abs(metres([36.817, -1.286], point) - 250) < 0.5, String(point));
  }
  const north = zoneRing(60, 10, 1000);
  assert.ok(Math.abs(metres([10, 60], north[16]) - 1000) < 1);
  for (const [lon] of zoneRing(0, 179.999, 5000)) {
    assert.ok(lon >= -180 && lon <= 180, String(lon));
  }
});

test("zone features mark main, draft and the selected circle, and skip unusable circles", () => {
  const zone = { id: "z1", name: "CBD", lat: -1.286, lon: 36.817, radius_m: 250, main: true };
  const circles = zoneFeatures(
    [
      zone,
      { ...zone, id: "z2", name: "Westlands", main: false },
      { ...zone, id: "z3", radius_m: 0 },
    ],
    [
      { ...zone, id: "d1", name: "New stage", main: false },
      { ...zone, id: "d2", lat: 95 },
    ],
    "z2",
  );
  assert.deepEqual(
    circles.features.map((item) => item.properties),
    [
      { id: "z1", name: "CBD", kind: "main", selected: false },
      { id: "z2", name: "Westlands", kind: "zone", selected: true },
      { id: "d1", name: "New stage", kind: "draft", selected: false },
    ],
  );
  assert.equal(
    zoneFeatures([{ ...zone, id: undefined }], [], null).features[0].properties.selected,
    false,
  );
});

test("the live map frames every marker and circle, or nothing when empty", () => {
  const empty = { type: "FeatureCollection", features: [] };
  assert.equal(mapBounds(empty, empty), null);
  const circles = zoneFeatures([{ name: "CBD", lat: -1.3, lon: 36.8, radius_m: 1000, main: true }]);
  const [[west, south], [east, north]] = mapBounds(markerFeatures([position()]), circles);
  assert.ok(west < 36.8 - 0.008 && east >= 36.817 && south < -1.3 - 0.008 && north >= -1.286);
});

test("a trip's own read keeps its checkpoints and refuses any shape the API never sends", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const [judged, plain] = fixtures.data.trips;
  const detail = await owner.trips.get(judged.id);
  assert.equal(detail.checkpoints.length, 8);
  assert.equal(detail.checkpoints.filter((checkpoint) => checkpoint.counted).length, 6);
  assert.equal(detail.checkpoints_passed, 6);
  const unjudged = await owner.trips.get(plain.id);
  assert.deepEqual(
    [unjudged.checkpoints, unjudged.checkpoints_total, unjudged.reasons],
    [[], null, []],
  );
  const listed = await owner.trips.list("2026-10-27", {});
  assert.ok(listed.items.every((trip) => !("checkpoints" in trip)));

  const { TripDetailOutSchema } = contracts;
  const point = judged.checkpoints[0];
  const extra = TripDetailOutSchema.parse({
    ...judged,
    route_key: null,
    tenant_id: "other",
    checkpoints: [{ ...point, tenant_id: "other" }],
  });
  assert.ok(!("tenant_id" in extra) && !("tenant_id" in extra.checkpoints[0]));
  const bad = [
    { counted: "yes" },
    { lat: "-1.28" },
    { lat: Infinity },
    { idx: 1.5 },
    { passed_at: "infinity" },
    { passed_at: "2026-10-27" },
  ];
  for (const change of bad) {
    assert.throws(
      () => TripDetailOutSchema.parse({ ...judged, checkpoints: [{ ...point, ...change }] }),
      undefined,
      JSON.stringify(change),
    );
  }
  for (const checkpoints of [undefined, null]) {
    assert.throws(() => TripDetailOutSchema.parse({ ...judged, checkpoints }));
  }
  assert.throws(() => TripDetailOutSchema.parse({ ...judged, reasons: ["unheard_of"] }));
});

test("checkpoints: counted beats passed, a missed one has no time, numbered by place and framed", () => {
  const checkpoint = (idx, overrides = {}) => ({
    idx,
    lat: -1 - idx,
    lon: 36 + idx,
    passed_at: "2026-10-27T07:42:00Z",
    counted: true,
    ...overrides,
  });
  assert.equal(checkpointState(checkpoint(1)), "counted");
  assert.equal(checkpointState(checkpoint(1, { counted: false })), "unordered");
  assert.equal(checkpointState(checkpoint(1, { counted: false, passed_at: null })), "missed");
  const marks = checkpointFeatures([
    checkpoint(3, { counted: false, passed_at: null }),
    checkpoint(1),
    checkpoint(2, { counted: false }),
    checkpoint(4, { lat: 91 }),
    checkpoint(5, { lon: Number.NaN }),
  ]);
  assert.deepEqual(
    marks.features.map((item) => item.properties),
    [
      { number: "1", state: "counted" },
      { number: "2", state: "unordered" },
      { number: "3", state: "missed" },
    ],
  );
  assert.deepEqual(marks.features[0].geometry.coordinates, [37, -2]);
  for (const state of ["counted", "unordered", "missed"]) {
    assert.ok(CHECKPOINT_STYLE[state].label, state);
  }
  const empty = { type: "FeatureCollection", features: [] };
  assert.deepEqual(mapBounds(empty, empty, marks), [
    [37, -4],
    [39, -2],
  ]);
});

test("plate labels reuse the style's own font stack, or are left out", () => {
  assert.deepEqual(
    styleFont([
      { id: "bg" },
      { layout: { "text-font": ["literal", ["Other"]] } },
      { layout: { "text-font": ["Noto Sans Regular"] } },
    ]),
    ["Noto Sans Regular"],
  );
  assert.equal(styleFont([{ layout: { visibility: "visible" } }]), null);
});

test("live polling backs off on failures up to five minutes and never storms", () => {
  assert.equal(pollDelay(15_000, 0, 1), 15_000);
  assert.equal(pollDelay(15_000, 0, 0), 11_250);
  assert.equal(pollDelay(15_000, 1, 1), 30_000);
  assert.equal(pollDelay(15_000, 3, 1), 120_000);
  assert.equal(pollDelay(15_000, 40, 1), POLL_MAX_MS);
  assert.equal(POLL_MAX_MS, 300_000);
  assert.equal(pollDelay(15_000, -2, 7), 15_000);
  for (let failures = 0; failures < 12; failures += 1) {
    assert.ok(pollDelay(15_000, failures, Math.random()) >= 11_250);
  }
  for (const status of [undefined, 408, 429, 500, 502, 503]) {
    assert.equal(pollRetryable(status), true, String(status));
  }
  for (const status of [400, 401, 403, 404, 409, 422]) {
    assert.equal(pollRetryable(status), false, String(status));
  }
});

test("office tracker actions send only validated bodies to the landed device routes", async () => {
  const tracker = fixtures.data.devices[0];
  const calls = [];
  const office = createOfficeServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(
        path === "/auth/step-up"
          ? { until: "2026-10-30T12:05:00Z" }
          : path === "/staff/devices" || request?.method === undefined
            ? tracker
            : undefined,
      );
    },
  });
  const stock = { imei: tracker.imei, model: "FMB140", sim_iccid: null, plate: "KDA 482Q" };
  assert.equal((await office.deviceCommands.addToStock(stock)).imei, tracker.imei);
  await office.deviceCommands.markCommissioned(tracker.imei);
  await office.deviceCommands.clearQuarantine(tracker.imei, true, "89254021234567890123");
  await office.devices.get(tracker.imei);
  await office.identity.stepUp("email_code", "123456");
  assert.deepEqual(calls, [
    { path: "/staff/devices", request: { method: "POST", body: stock } },
    { path: `/staff/devices/${tracker.imei}/commissioned`, request: { method: "POST", body: {} } },
    {
      path: `/staff/devices/${tracker.imei}/quarantine/clear`,
      request: {
        method: "POST",
        body: { accept_iccid: true, expected_iccid: "89254021234567890123" },
      },
    },
    { path: `/staff/devices/${tracker.imei}`, request: {} },
    {
      path: "/auth/step-up",
      request: { method: "POST", body: { method: "email_code", code: "123456" } },
    },
  ]);
  assert.throws(() => office.deviceCommands.addToStock({ ...stock, status: "assigned" }));
  assert.throws(() => office.deviceCommands.addToStock({ ...stock, imei: "35209308963451" }));
  assert.throws(() => office.deviceCommands.addToStock({ ...stock, model: "" }));
  assert.throws(() => office.deviceCommands.markCommissioned("../../me"));
  assert.throws(() => office.deviceCommands.clearQuarantine(tracker.imei, "yes", null));
  assert.throws(() => office.deviceCommands.clearQuarantine(tracker.imei, true, "8925"));
  assert.throws(() => office.devices.get("352093089634510/commands"));
  assert.throws(() => office.identity.stepUp("email_code", "12345"));
  assert.equal(calls.length, 5);

  const gate = (method, path) => contracts.matchOperation(method, path)?.key;
  assert.equal(gate("POST", "/staff/devices"), "stockAdd");
  assert.equal(gate("GET", `/staff/devices/${tracker.imei}`), "device");
  assert.equal(gate("GET", "/staff/devices/rejected"), "rejectedDevices");
  assert.equal(gate("POST", `/staff/devices/${tracker.imei}/commissioned`), "deviceCommissioned");
  assert.equal(gate("POST", `/staff/devices/${tracker.imei}/quarantine/clear`), "quarantineClear");
  assert.equal(gate("POST", "/staff/devices/rejected/commissioned"), undefined);
  const stockAdd = contracts.operations.find((row) => row.key === "stockAdd");
  const clear = contracts.operations.find((row) => row.key === "quarantineClear");
  assert.deepEqual(contracts.validateMutationBody(stockAdd, stock), stock);
  assert.throws(() =>
    contracts.validateMutationBody(stockAdd, {
      ...stock,
      tenant_id: fixtures.actors.owner.tenant_id,
    }),
  );
  assert.throws(() =>
    contracts.validateMutationBody(clear, { accept_iccid: true, imei: tracker.imei }),
  );
  assert.throws(() => contracts.validateMutationBody(clear, {}));
});
test("the audit gateway pages by before, filters by action, and refuses a bad filter before transport", async () => {
  const calls = [];
  const office = createOfficeServices({
    async request(path, decoder, options) {
      calls.push({ path, options });

      return decoder.parse({ items: fixtures.data.audit.slice(0, 1), before: 103 });
    },
  });
  const page = await office.audit.list({ q: " Cash handin. ", cursor: "200", limit: 1 });
  assert.deepEqual(calls, [
    { path: "/staff/audit", options: { query: { limit: 1, before: "200", what: "cash_handin." } } },
  ]);
  assert.equal(page.next_cursor, "103");
  await assert.rejects(
    office.audit.list({ q: "<img src=x onerror=alert(1)>" }),
    (error) => error.code === "audit_filter_invalid",
  );
  assert.equal(calls.length, 1);

  const demo = createOfficeServices(createDemoTransport("office"));
  const first = await demo.audit.list({ limit: 2 });
  assert.deepEqual(
    first.items.map((row) => row.id),
    [103, 102],
  );
  assert.equal(first.next_cursor, "102");
  const second = await demo.audit.list({ limit: 2, cursor: first.next_cursor });
  assert.deepEqual(
    second.items.map((row) => row.id),
    [101],
  );
  assert.equal(second.next_cursor, null);
  const filtered = await demo.audit.list({ q: "alert." });
  assert.deepEqual(
    filtered.items.map((row) => row.what),
    ["alert.acknowledge"],
  );
});

test("the phone change posts the trimmed number and a six-digit code, and refuses a bad code before transport", async () => {
  const calls = [];
  const profile = await createOwnerServices(createDemoTransport("owner")).identity.profile();
  const owner = createOwnerServices({
    async request(path, decoder, options) {
      calls.push({ path, options });

      return decoder.parse(path === "/me/phone" ? { status: "sent_if_available" } : profile);
    },
  });
  assert.deepEqual(await owner.identity.phoneChange(" 0712 345678 "), {
    status: "sent_if_available",
  });
  assert.deepEqual((await owner.identity.phoneVerify(" 123456 ")).user_id, profile.user_id);
  assert.deepEqual(calls, [
    { path: "/me/phone", options: { method: "POST", body: { phone: "0712 345678" } } },
    { path: "/me/phone/verify", options: { method: "POST", body: { code: "123456" } } },
  ]);
  for (const bad of ["12345", "1234567", "12a456", "<b>1</b>"]) {
    assert.throws(() => owner.identity.phoneVerify(bad));
  }
  assert.throws(() => owner.identity.phoneChange("0712"));
  assert.equal(calls.length, 2);
});

test("an invitation is read from the link's fragment and accepted with a well-formed token only", async () => {
  const { inviteTokenFrom } = await load("features/tenancy/src/index.ts");
  const token = crypto.randomBytes(16).toString("base64url");
  assert.equal(token.length, 22);
  assert.equal(inviteTokenFrom(`#${token}`), token);
  for (const hash of [
    "",
    "#",
    `#${token}x`,
    `#${token.slice(1)}`,
    `#${token.slice(1)}=`,
    "#<b>x</b>",
  ]) {
    assert.equal(inviteTokenFrom(hash), null);
  }
  const membership = {
    tenant_id: "00000000-0000-4000-8000-000000000901",
    role: "viewer",
    vehicle_scope: null,
  };
  const calls = [];
  const owner = createOwnerServices({
    async request(path, decoder, options) {
      calls.push({ path, options });

      return decoder.parse(membership);
    },
  });
  assert.deepEqual(await owner.members.acceptInvite(token), membership);
  assert.deepEqual(calls, [
    { path: "/invites/accept", options: { method: "POST", body: { token } } },
  ]);
  for (const bad of ["", ` ${token}`, `${token}/x`, "../invites", token.slice(2)]) {
    assert.throws(() => owner.members.acceptInvite(bad));
  }
  assert.equal(calls.length, 1);
});

test("the noise writes take only a kind and a value, and the platform default takes no null", () => {
  const FLEET = "00000000-0000-4000-8000-000000000001";
  const platform = contracts.matchOperation("PATCH", "/staff/noise-visibility");
  const fleet = contracts.matchOperation("PATCH", `/staff/noise-visibility/fleets/${FLEET}`);
  const owner = contracts.matchOperation("PUT", "/fleet/noise-runs/visibility");
  assert.equal(platform?.key, "noisePlatformSet");
  assert.equal(fleet?.key, "noiseFleetSet");
  assert.equal(owner?.key, "noiseVisibilitySet");
  assert.ok(!contracts.matchOperation("PATCH", "/fleet/noise-runs/visibility"));
  for (const key of ["noisePlatform", "noisePlatformSet", "noiseFleet", "noiseFleetSet"]) {
    assert.ok(contracts.isOperationAvailable(key), key);
  }

  const show = { kind: "fuel", shown: true };
  const clear = { kind: "fuel", shown: null };
  assert.deepEqual(contracts.validateMutationBody(platform, show), show);
  assert.throws(() => contracts.validateMutationBody(platform, clear));
  assert.deepEqual(contracts.validateMutationBody(fleet, clear), clear);
  assert.deepEqual(contracts.validateMutationBody(owner, clear), clear);
  for (const operation of [platform, fleet, owner]) {
    assert.throws(() => contracts.validateMutationBody(operation, { ...show, tenant_id: FLEET }));
    assert.throws(() => contracts.validateMutationBody(operation, { kind: "trip", shown: true }));
  }
});

test("the engine thresholds read and write are staff-only, and a change may carry a list of band hours", () => {
  const read = contracts.matchOperation("GET", "/staff/engine-thresholds");
  const write = contracts.matchOperation("PATCH", "/staff/engine-thresholds");
  assert.equal(read?.key, "engineThresholds");
  assert.equal(write?.key, "engineThresholdsSet");
  assert.ok(!contracts.matchOperation("PATCH", "/fleet/engine-thresholds"));
  for (const key of ["engineThresholds", "engineThresholdsSet"]) {
    assert.ok(contracts.isOperationAvailable(key), key);
  }

  const bands = { expected_version: 3, changes: { norm_band_hours: [5, 10, 16, 20] } };
  const one = { expected_version: 3, changes: { norm_min_trips: 5 }, note: "fewer trips" };
  const stay = { expected_version: 3, changes: { arrive_min_stay_s: 45, arrive_stay_m: 50 } };
  const park = { expected_version: 3, changes: { park_radius_m: 4000 } };
  const edge = { expected_version: 3, changes: { edge_m: 150 } };
  assert.deepEqual(contracts.validateMutationBody(write, bands), bands);
  assert.deepEqual(contracts.validateMutationBody(write, one), one);
  assert.deepEqual(contracts.validateMutationBody(write, stay), stay);
  assert.deepEqual(contracts.validateMutationBody(write, park), park);
  assert.deepEqual(contracts.validateMutationBody(write, edge), edge);
  assert.throws(() => contracts.validateMutationBody(write, { ...one, tenant_id: "x" }));
});

test("a route's usual trip is a read by route key, and the key keeps to its own shape", () => {
  assert.equal(
    contracts.matchOperation("GET", "/routes/kencom-kariakor-2/norms")?.key,
    "routeNorms",
  );
  assert.ok(!contracts.matchOperation("PATCH", "/routes/kencom-kariakor-2/norms"));
  assert.ok(!contracts.matchOperation("GET", "/routes/Kencom/norms"));
  assert.ok(contracts.isOperationAvailable("routeNorms"));
  assert.equal(
    contracts.operationPath("routeNorms", { routeKey: "kencom-kariakor-2" }),
    "/routes/kencom-kariakor-2/norms",
  );
  for (const routeKey of ["", "Kencom", "a/b", "../x", "a".repeat(61)]) {
    assert.throws(() => contracts.operationPath("routeNorms", { routeKey }), routeKey);
  }
  const band = {
    band_start_hour: 5,
    band_end_hour: 10,
    trips: 14,
    duration_p25_s: 2160,
    duration_p50_s: 2520,
    duration_p75_s: 3060,
    distance_p25_m: 18100,
    distance_p50_m: 18500,
    distance_p75_m: 19200,
    distance_source: "odometer",
    computed_at: "2026-11-13T03:00:00Z",
  };
  assert.deepEqual(contracts.RouteNormsOutSchema.parse({ items: [band] }).items, [band]);
  assert.deepEqual(
    contracts.RouteNormsOutSchema.parse({ items: [{ ...band, plate: "KDA 1" }] }).items,
    [band],
  );
  assert.equal(contracts.TripDetailOutSchema.shape.route_key.parse(null), null);
});

test("each portal's API proxy answers every method its operations use", () => {
  const exported = (portal) =>
    new Set(
      [
        ...fs
          .readFileSync(
            path.join(root, `apps/web/${portal}/src/app/api/rada/[...path]/route.ts`),
            "utf8",
          )
          .matchAll(/^export function (GET|POST|PATCH|PUT|DELETE)\(/gm),
      ].map(([, method]) => method),
    );
  const confirmed = contracts.operations.filter((operation) => operation.confirmed);
  const needs = {
    office: confirmed,
    owner: confirmed.filter((operation) => !operation.path.startsWith("/staff")),
  };
  for (const [portal, operations] of Object.entries(needs)) {
    const handlers = exported(portal);
    for (const operation of operations) {
      assert.ok(
        handlers.has(operation.method),
        `${portal} proxy lacks ${operation.method} for ${operation.key}`,
      );
    }
  }
  assert.ok(confirmed.some((operation) => operation.method === "PATCH"));
});

test("the demo keeps the owner's choice over the fleet's value and the fleet's over the default", async () => {
  const FLEET = "00000000-0000-4000-8000-000000000001";
  const VEHICLE = "00000000-0000-4000-8000-000000000002";
  const owner = createOwnerServices(createDemoTransport("owner"));
  const office = createOfficeServices(createDemoTransport("office"));
  const fuel = ({ items }) => items.find((item) => item.kind === "fuel");

  assert.deepEqual(fuel(await office.noise.platform()), {
    kind: "fuel",
    platform: false,
    fleet: null,
    owner: null,
    shown: false,
  });
  assert.equal(fuel(await office.noise.setPlatform("fuel", true)).shown, true);
  assert.equal(fuel(await office.noise.setFleet(FLEET, "fuel", false)).shown, false);
  const cleared = fuel(await office.noise.setFleet(FLEET, "fuel", null));
  assert.equal(cleared.fleet, null);
  assert.equal(cleared.shown, true);

  assert.deepEqual((await owner.noise.runs(VEHICLE, "2026-11-05")).items, []);
  assert.equal(fuel(await owner.noise.setVisibility("fuel", true)).owner, true);
  const { items } = await owner.noise.runs(VEHICLE, "2026-11-05");
  assert.deepEqual(
    items.map((run) => run.kind),
    ["fuel"],
  );
  const followed = fuel(await owner.noise.setVisibility("fuel", null));
  assert.equal(followed.owner, null);
  assert.equal(followed.shown, false);
});

test("the phone list opens counted pages by offset, linked pages by cursor and leaves capped reads alone", async () => {
  const { nextStep, pageRequest, pageSummary, settledSteps } = await load(
    "packages/ui-native/src/paging.ts",
  );
  const counted = contracts.numberedPage([], 112);
  assert.deepEqual(pageRequest(25, "", []), { limit: 25 });
  const second = nextStep(counted, [], 25);
  assert.deepEqual(second, { offset: 25 });
  assert.deepEqual(pageRequest(25, "KDA", [second]), { limit: 25, q: "KDA", offset: 25 });
  assert.equal(pageSummary(counted, [second], 25), "Showing 26–50 of 112");
  const fifth = [25, 50, 75, 100].map((offset) => ({ offset }));
  assert.equal(nextStep(counted, fifth, 25), null);
  assert.equal(pageSummary(counted, fifth, 25), "Showing 101–112 of 112");
  assert.equal(settledSteps(counted, fifth, 25), null);
  assert.deepEqual(settledSteps(contracts.numberedPage([], 60), fifth, 25), [
    { offset: 25 },
    { offset: 50 },
  ]);
  assert.deepEqual(settledSteps(contracts.numberedPage([], 0), [second], 25), []);
  assert.equal(pageSummary(contracts.numberedPage([], 0), [], 25), "No results");

  const linked = { items: [], next_cursor: "opaque-2" };
  const cursor = nextStep(linked, [], 25);
  assert.deepEqual(cursor, { cursor: "opaque-2" });
  assert.deepEqual(pageRequest(25, "", [cursor]), { limit: 25, cursor: "opaque-2" });
  assert.equal(pageSummary(linked, [cursor], 25), "Page 2");
  assert.equal(nextStep({ items: [], next_cursor: null }, [cursor], 25), null);
  assert.equal(settledSteps(linked, [cursor], 25), null);

  const capped = contracts.boundedPage([{}], 100);
  assert.equal(nextStep(capped, [], 100), null);
  assert.equal(settledSteps(capped, [], 100), null);
  assert.equal(pageSummary(capped, [], 100), "1 result shown");
  assert.equal(pageSummary(null, [second], 25), "");
});

test("sample mode counts and pages the fleet and Hesabu as the API does", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const ids = (rows, key) => rows.map((row) => row[key]);
  const size = 3;

  const vehicles = fixtures.data.vehicles;
  const fleet = [
    await owner.fleet.list({ limit: size }),
    await owner.fleet.list({ limit: size, offset: size }),
  ];
  assert.deepEqual(
    fleet.map((page) => page.total),
    [vehicles.length, vehicles.length],
  );
  assert.equal(fleet[0].items.length, size);
  assert.deepEqual(ids([...fleet[0].items, ...fleet[1].items], "id"), ids(vehicles, "id"));

  const rows = fixtures.data.hesabu;
  const takings = [
    await owner.payments.list({ limit: size }),
    await owner.payments.list({ limit: size, offset: size }),
  ];
  assert.deepEqual(
    takings.map((page) => page.total),
    [rows.length, rows.length],
  );
  assert.ok(takings[0].day);
  assert.equal(takings[1].day, takings[0].day);
  assert.deepEqual(
    ids([...takings[0].items, ...takings[1].items], "vehicle_id"),
    ids(rows, "vehicle_id"),
  );
  const found = await owner.payments.list({ limit: size, q: rows[1].plate });
  assert.equal(found.total, 1);
  assert.equal(found.items[0].vehicle_id, rows[1].vehicle_id);
});

const install = await load("features/install/src/index.ts");
const SUNDAY_NIGHT = Date.parse("2026-11-22T22:30:00Z");
const fix = (time, extra = {}) => ({
  time,
  lat: -1.28,
  lon: 36.81,
  sats: 10,
  ignition: 1,
  voltage_mv: 14000,
  received_at: time,
  speed: 0,
  ...extra,
});

test("the technician's jobs read sends from and to under the generated bounds and refuses anything else", async () => {
  const calls = [];
  const http = {
    async request(path, decoder, request) {
      calls.push({ path, query: request.query });

      return decoder.parse(path === "/staff/jobs" ? { items: [], total: 0 } : { items: [] });
    },
  };
  assert.deepEqual(install.INSTALL_JOB_STATUSES, [
    "scheduled",
    "checks_running",
    "live",
    "returned",
    "cancelled",
  ]);
  const range = install.jobDateRange("today", new Date(SUNDAY_NIGHT));
  await install.createInstallGateway(http).list({ status: "live", ...range });
  assert.deepEqual(calls[0], {
    path: "/jobs",
    query: { limit: 100, status: "live", ...range },
  });
  for (const params of [{ status: "done" }, { from: "yesterday" }, { limit: 501 }]) {
    await assert.rejects(install.createInstallGateway(http).list(params));
  }
  assert.equal(calls.length, 1);
  await install.createOfficeJobsGateway(http).list({ limit: 25, ...range });
  assert.deepEqual(calls[1].query, { limit: 25, ...range });
  assert.throws(() => contracts.ListParamsSchema.parse({ from: range.from }));
});

test("quick date choices bound scheduled_for in Nairobi days, the week from Monday", () => {
  assert.deepEqual(install.jobDateRange("any", new Date(SUNDAY_NIGHT)), {});
  assert.deepEqual(install.jobDateRange("today", new Date(SUNDAY_NIGHT)), {
    from: "2026-11-22T21:00:00.000Z",
    to: "2026-11-23T21:00:00.000Z",
  });
  assert.deepEqual(install.jobDateRange("week", new Date(SUNDAY_NIGHT)), {
    from: "2026-11-22T21:00:00.000Z",
    to: "2026-11-29T21:00:00.000Z",
  });
  assert.deepEqual(install.jobDateRange("week", new Date("2026-11-22T10:00:00Z")), {
    from: "2026-11-15T21:00:00.000Z",
    to: "2026-11-22T21:00:00.000Z",
  });
});

test("an identify poll ends on a settled reply, gives up after its attempts and stops when cancelled", async () => {
  const port = (statuses) => {
    const seen = { posts: 0, polls: 0 };

    return {
      seen,
      async identify() {
        seen.posts += 1;

        return { command_id: 7 };
      },
      async identifyReply(jobId, commandId) {
        assert.equal(commandId, 7);
        const status = statuses[Math.min(seen.polls, statuses.length - 1)];
        seen.polls += 1;

        return {
          status,
          response: status === "answered" ? "INI:2026/11/22 8:00 RTC:2026/11/22 8:01" : null,
          created_at: "2026-11-22T05:00:00Z",
          sent_at: status === "queued" ? null : "2026-11-22T05:00:02Z",
          answered_at: status === "answered" ? "2026-11-22T05:00:05Z" : null,
        };
      },
    };
  };
  const instant = async () => {};
  const jobId = fixtures.data.jobs[1].id;
  const answered = port(["queued", "sent", "answered", "answered"]);
  const replies = [];
  const outcome = await install.identifyTracker(answered, jobId, {
    wait: instant,
    onReply: (reply) => replies.push(reply.status),
  });
  assert.equal(outcome.settled, true);
  assert.equal(outcome.reply.status, "answered");
  assert.deepEqual(replies, ["queued", "sent", "answered"]);
  assert.equal(install.IDENTIFY_POLL_DELAYS_MS.length, 10);
  assert.ok(install.IDENTIFY_POLL_DELAYS_MS.reduce((sum, ms) => sum + ms, 0) > 60_000);
  for (const status of ["timeout", "expired", "cancelled"]) {
    assert.equal(
      (await install.identifyTracker(port([status]), jobId, { wait: instant })).settled,
      true,
    );
  }

  const silent = port(["queued"]);
  const waiting = await install.identifyTracker(silent, jobId, {
    wait: instant,
    delays: [1, 1, 1],
  });
  assert.equal(waiting.settled, false);
  assert.equal(silent.seen.polls, 3);

  const early = new AbortController();
  early.abort();
  const unasked = port(["answered"]);
  await assert.rejects(
    install.identifyTracker(unasked, jobId, { signal: early.signal }),
    (error) => error.name === "AbortError",
  );
  assert.equal(unasked.seen.posts, 0);

  const leaving = new AbortController();
  const left = port(["queued"]);
  const pending = install.identifyTracker(left, jobId, {
    signal: leaving.signal,
    delays: [60_000],
  });
  setTimeout(() => leaving.abort(), 5);
  await assert.rejects(pending, (error) => error.name === "AbortError");
  assert.equal(left.seen.polls, 0);
});

test("live status ages a report on the database clock, backs off gently and pages positions on the last time", async () => {
  const status = (received, extra = {}) => ({
    ...fixtures.data.jobStatus[0],
    at: "2026-11-22T08:10:00Z",
    received_at: received,
    time: received,
    ...extra,
  });
  assert.deepEqual(install.trackerFreshness(status("2026-11-22T08:09:30Z")), {
    state: "reporting",
    ageMs: 30_000,
    clockBehindMs: null,
  });
  assert.equal(install.trackerFreshness(status("2026-11-22T08:05:00Z")).state, "quiet");
  assert.equal(install.trackerFreshness(status(null, { online: true })).state, "connected");
  assert.equal(install.trackerFreshness(status(null, { online: false })).state, "offline");
  assert.equal(
    install.trackerFreshness(status("2026-11-22T08:09:30Z", { time: "2026-11-22T08:06:30Z" }))
      .clockBehindMs,
    180_000,
  );

  assert.equal(install.nextLivePollMs(0), install.LIVE_POLL_MS);
  assert.equal(install.nextLivePollMs(1), 2 * install.LIVE_POLL_MS);
  assert.equal(install.nextLivePollMs(9), 120_000);
  assert.equal(install.nextLivePollMs(0, 90), 90_000);

  const times = Array.from({ length: 8 }, (_, i) => `2026-11-22T08:0${i}:00Z`);
  const merged = install.mergeFixes(
    times.slice(0, 5).map((t) => fix(t)),
    [fix(times[4]), ...times.slice(5).map((t) => fix(t))],
  );
  assert.deepEqual(
    merged.map((row) => row.time),
    times.slice(2),
  );

  const asked = [];
  const full = Array.from({ length: install.JOB_POSITIONS_PAGE }, (_, i) =>
    fix(new Date(Date.parse("2026-11-22T08:00:00Z") + i * 1000).toISOString()),
  );
  const read = await install.readTrackerLive(
    {
      status: async () => status("2026-11-22T08:09:30Z"),
      positions: async (jobId, since) => {
        asked.push(since);

        return { items: asked.length === 1 ? full : [fix("2026-11-22T08:09:00Z")] };
      },
    },
    fixtures.data.jobs[1].id,
    "2026-11-22T07:59:00Z",
  );
  assert.deepEqual(asked, ["2026-11-22T07:59:00Z", full.at(-1).time]);
  assert.equal(read.fixes.length, install.JOB_POSITIONS_PAGE + 1);
});

test("sample mode identifies the unit, shows its live status and positions, and filters jobs by date", async () => {
  let clock = SUNDAY_NIGHT;
  const http = createDemoTransport("technician", () => clock);
  const operations = install.createInstallOperations(http);
  const [scheduled, running] = fixtures.data.jobs;

  const identified = await install.identifyTracker(operations, running.id, {
    wait: async () => {},
  });
  assert.equal(identified.settled, true);
  assert.equal(identified.reply.status, "answered");
  assert.match(identified.reply.response, /^INI:2026\/11\/23 1:30 RTC:/);
  await assert.rejects(
    operations.identifyReply(running.id, identified.commandId + 1),
    (error) => error.code === "command_not_found",
  );
  const first = await operations.identify(running.id);
  assert.deepEqual(await operations.identify(running.id), first);

  const live = await operations.status(running.id);
  assert.equal(live.imei, running.imei);
  assert.equal(install.trackerFreshness(live).state, "reporting");
  const { items } = await operations.positions(running.id);
  assert.equal(items.length, 89);
  assert.ok(
    items.every((row, i) => i === 0 || Date.parse(row.time) > Date.parse(items[i - 1].time)),
  );
  assert.ok(Date.parse(items[0].time) > SUNDAY_NIGHT - 15 * 60_000);
  assert.ok(items.some((row) => row.ignition === 1) && items.some((row) => row.ignition === 0));
  clock += 30_000;
  const newer = await operations.positions(running.id, items.at(-1).time);
  assert.deepEqual(
    newer.items.map((row) => Date.parse(row.time) - Date.parse(items.at(-1).time)),
    [10_000, 20_000, 30_000],
  );
  for (const read of [operations.status, operations.positions, operations.identify]) {
    await assert.rejects(read(scheduled.id), (error) => error.code === "job_state");
  }

  const jobs = install.createInstallGateway(http);
  const all = await jobs.list({});
  assert.equal(all.items.length, fixtures.data.jobs.length + 1);
  assert.ok(
    all.items.every(
      (row, i) =>
        i === 0 || Date.parse(row.scheduled_for) >= Date.parse(all.items[i - 1].scheduled_for),
    ),
  );
  const today = await jobs.list(install.jobDateRange("today", new Date(clock)));
  assert.deepEqual(
    today.items.map((row) => row.plate),
    ["KDM 618P"],
  );
  assert.deepEqual(
    (
      await jobs.list({ status: "scheduled", ...install.jobDateRange("week", new Date(clock)) })
    ).items.map((row) => row.plate),
    ["KDM 618P"],
  );
  assert.deepEqual(
    (await jobs.list({ status: "checks_running" })).items.map((row) => row.id),
    [running.id],
  );
  assert.equal(
    (await install.createOfficeJobsGateway(createDemoTransport("office", () => clock)).list({}))
      .total,
    fixtures.data.jobs.length,
  );
});

test("Hesabu pages after the first stay on the first page's operating day when 03:00 passes", async () => {
  const payments = await load("features/payments/src/index.ts");
  const rows = fixtures.data.hesabu;
  const asked = [];
  let today = "2026-11-22";
  const owner = createOwnerServices({
    async request(path, decoder, { query }) {
      assert.equal(path, "/payments/hesabu");
      asked.push(query);
      const offset = query.offset ?? 0;

      return decoder.parse({
        day: query.day ?? today,
        items: rows.slice(offset, offset + query.limit),
        total: rows.length,
      });
    },
  });
  const size = 2;
  const read = payments.createHesabuReader(owner.payments);
  const first = await read({ limit: size });
  today = "2026-11-23";
  const second = await read({ limit: size, offset: size });
  assert.equal(second.day, first.day);
  assert.deepEqual(
    [...first.items, ...second.items].map((row) => row.vehicle_id),
    rows.slice(0, 2 * size).map((row) => row.vehicle_id),
  );
  assert.deepEqual(asked.slice(0, 2), [
    { limit: size },
    { limit: size, offset: size, day: "2026-11-22" },
  ]);

  const restarted = await read({ limit: size, offset: 0 });
  assert.equal(restarted.day, "2026-11-23");
  assert.equal(Object.hasOwn(asked[2], "day"), false);
  await read({ limit: size, offset: size });
  assert.equal(asked[3].day, "2026-11-23");

  const earlier = payments.createHesabuReader(owner.payments, "2026-11-02");
  assert.equal((await earlier({ limit: size })).day, "2026-11-02");
  await earlier({ limit: size, offset: size });
  assert.deepEqual(
    asked.slice(4).map((query) => query.day),
    ["2026-11-02", "2026-11-02"],
  );
});

test("cash is taken for today and the 31 operating days before it", async () => {
  const { takesCash } = await load("features/payments/src/index.ts");
  assert.equal(takesCash("2026-12-16", "2026-12-16"), true);
  assert.equal(takesCash("2026-11-15", "2026-12-16"), true);
  assert.equal(takesCash("2026-11-14", "2026-12-16"), false);
  assert.equal(takesCash("2026-12-17", "2026-12-16"), false);
});

test("the office vehicle move names its consequence in full and sends the reason the API requires", async () => {
  const { reassignConsequence, reassignReasonGiven, REASSIGN_REASON_MAX } = await load(
    "features/fleet/src/index.ts",
  );
  const consequence = reassignConsequence("KDM 295M", "101", "Kawangware Line Partners");
  assert.match(consequence, /^KDM 295M moves to 101\./);
  assert.match(consequence, /Its tracker moves with it\./);
  assert.match(
    consequence,
    /Past trips, takings and invoices stay with Kawangware Line Partners\./,
  );
  assert.match(consequence, /The open payment target is closed\./);
  assert.match(consequence, /This cannot be undone from this screen\./);
  assert.match(
    reassignConsequence("KDM 295M", "101", null),
    /stay with its current fleet/,
    "an unnamed old fleet still says where the history stays",
  );
  assert.equal(reassignReasonGiven("   "), false);
  assert.equal(reassignReasonGiven("Sold to Mwangi"), true);
  assert.equal(reassignReasonGiven("x".repeat(REASSIGN_REASON_MAX + 1)), false);

  const vehicle = fixtures.data.vehicles[0];
  const fleet = fixtures.data.customers[0];
  const writes = [];
  const office = createOfficeServices({
    async request(path, decoder, request) {
      writes.push({ path, method: request.method, body: request.body });

      return decoder.parse({
        vehicle_id: vehicle.id,
        tenant_id: fleet.id,
        plate: vehicle.plate,
        current_imei: vehicle.current_imei,
      });
    },
  });
  const moved = await office.vehicleCommands.reassign(vehicle.id, fleet.id, "  Sold to Mwangi  ");
  assert.equal(moved.tenant_id, fleet.id);
  assert.equal(moved.plate, vehicle.plate);
  assert.deepEqual(writes, [
    {
      path: `/staff/vehicles/${vehicle.id}/reassign`,
      method: "POST",
      body: { to_tenant: fleet.id, reason: "Sold to Mwangi" },
    },
  ]);
  assert.throws(() => office.vehicleCommands.reassign("../other", fleet.id, "Sold"));
  assert.throws(() => office.vehicleCommands.reassign(vehicle.id, fleet.id, " "));
  const reassign = contracts.operations.find((item) => item.key === "vehicleReassign");
  assert.deepEqual(
    contracts.validateMutationBody(reassign, { to_tenant: fleet.id, reason: "Sold" }),
    {
      to_tenant: fleet.id,
      reason: "Sold",
    },
  );
  assert.throws(() =>
    contracts.validateMutationBody(reassign, { to_tenant: fleet.id, reason: "" }),
  );
  assert.throws(() =>
    contracts.validateMutationBody(reassign, {
      to_tenant: fleet.id,
      reason: "Sold",
      tenant_id: fleet.id,
    }),
  );
});

test("only a super admin is offered the vehicle move, and the API is still asked", () => {
  assert.equal(access.isSuperAdmin({ role: "super" }), true);
  for (const role of ["ops", "finance", "support", null]) {
    assert.equal(access.isSuperAdmin({ role }), false, `${role} is not a super admin`);
  }
  assert.equal(access.isSuperAdmin(null), false);
  assert.equal(contracts.isOperationAvailable("vehicleReassign"), true);
});

test("a live trip, a refused move and an unknown member read as sentences, not codes", async () => {
  const { ApiError } = await load("packages/api-client/src/index.ts");
  assert.match(new ApiError(409, "trip_live").message, /on a trip right now/);
  assert.match(new ApiError(409, "trip_live").message, /Close the trip first/);
  assert.match(new ApiError(403, "permission_denied").message, /do not have permission/);
  assert.match(new ApiError(403, "tenant_inactive").message, /suspended or closed/);
  assert.match(new ApiError(404, "vehicle_not_found").message, /could not be found/);
  assert.match(new ApiError(404, "tenant_not_found").message, /fleet was not found/);
  assert.match(new ApiError(400, "same_tenant").message, /already in that fleet/);
  assert.match(new ApiError(400, "reason_invalid").message, /why this vehicle is moving/);
  assert.match(new ApiError(400, "member_unknown").message, /no longer on this account/);
  assert.match(new ApiError(400, "users_required").message, /Choose who this vehicle belongs to/);
  for (const error of [
    new ApiError(409, "trip_live"),
    new ApiError(403, "permission_denied"),
    new ApiError(400, "member_unknown"),
  ]) {
    assert.equal(error.reference, null);
    assert.ok(error.message.endsWith("."));
  }
});

test("the vehicle member picker never narrows a member who sees every vehicle", async () => {
  const { seesNoVehicle, vehicleMemberIds, vehicleMemberPicker, vehicleMembersChanged } =
    await load("features/tenancy/src/index.ts");
  const everyone = {
    user_id: fixtures.data.members[0].user_id,
    name: "James Kamau",
    role: "owner",
    vehicle_scope: null,
    since: "2026-10-27T07:42:00Z",
  };
  const scoped = {
    ...everyone,
    user_id: fixtures.data.members[1].user_id,
    name: "Mary Njeri",
    role: "manager",
    vehicle_scope: ["kdm 295m"],
  };
  const elsewhere = {
    ...scoped,
    user_id: fixtures.data.members[2].user_id,
    name: "Peter Mwangi",
    role: "viewer",
    vehicle_scope: ["KDN 100A"],
  };
  const nowhere = {
    ...scoped,
    user_id: "00000000-0000-4000-8000-000000000603",
    name: "Alice Wairimu",
    vehicle_scope: [],
  };
  const picker = vehicleMemberPicker([everyone, scoped, elsewhere, nowhere], "KDM 295M");
  assert.deepEqual(
    picker.everyVehicle.map((member) => member.name),
    ["James Kamau"],
  );
  assert.deepEqual(
    picker.choices.map((choice) => [choice.name, choice.belongs]),
    [
      ["Mary Njeri", true],
      ["Peter Mwangi", false],
      ["Alice Wairimu", false],
    ],
  );
  assert.deepEqual(vehicleMemberIds(picker, [everyone.user_id, scoped.user_id]), [scoped.user_id]);
  assert.deepEqual(vehicleMemberIds(picker, []), []);
  assert.equal(vehicleMembersChanged(picker, [scoped.user_id]), false);
  assert.equal(vehicleMembersChanged(picker, [scoped.user_id, everyone.user_id]), false);
  assert.equal(vehicleMembersChanged(picker, []), true);
  assert.equal(vehicleMembersChanged(picker, [scoped.user_id, nowhere.user_id]), true);
  assert.equal(seesNoVehicle(nowhere), true);
  assert.equal(seesNoVehicle(everyone), false);
  assert.equal(seesNoVehicle(scoped), false);

  const vehicle = fixtures.data.vehicles[0];
  const writes = [];
  const owner = createOwnerServices({
    async request(path, decoder, request) {
      writes.push({ path, method: request.method, body: request.body });

      return decoder.parse(undefined);
    },
  });
  await owner.members.setVehicleMembers(vehicle.id, [scoped.user_id]);
  await owner.members.setVehicleMembers(vehicle.id, []);
  assert.deepEqual(writes, [
    {
      path: `/fleet/vehicles/${vehicle.id}/members`,
      method: "PUT",
      body: { user_ids: [scoped.user_id] },
    },
    { path: `/fleet/vehicles/${vehicle.id}/members`, method: "PUT", body: { user_ids: [] } },
  ]);
  assert.throws(() => owner.members.setVehicleMembers("../other", []));
  assert.throws(() => owner.members.setVehicleMembers(vehicle.id, ["not-a-uuid"]));
  const set = contracts.operations.find((item) => item.key === "vehicleMembersSet");
  assert.deepEqual(contracts.validateMutationBody(set, { user_ids: [] }), { user_ids: [] });
  assert.throws(() => contracts.validateMutationBody(set, {}));
  assert.throws(() =>
    contracts.validateMutationBody(set, {
      user_ids: [],
      tenant_id: fixtures.actors.owner.tenant_id,
    }),
  );
});

test("a fleet's stage suggestions check every id before transport and send only the zone, name and note", async () => {
  const zone = "00000000-0000-4000-8000-000000000300";
  const id = "00000000-0000-4000-8000-000000000a51";
  const suggestion = {
    id,
    tenant_name: null,
    zone_id: zone,
    zone_name: "CBD",
    lat: -1.286,
    lon: 36.817,
    name: "Koja",
    note: null,
    status: "open",
    suggested_at: "2026-12-03T07:00:00Z",
    suggested_by_name: "James Kamau",
    decided_at: null,
    decision_note: null,
    stage_id: null,
    stage_name: null,
  };
  const calls = [];
  const owner = createOwnerServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(
        path.endsWith("/stage-candidates")
          ? { items: [] }
          : request.method
            ? suggestion
            : { items: [suggestion], total: 1 },
      );
    },
  });
  const listed = await owner.stageSuggestions.list({ limit: 25, offset: 25, status: "open" });
  assert.deepEqual(listed, { items: [suggestion], next_cursor: null, total: 1 });
  assert.deepEqual(calls.at(-1), {
    path: "/fleet/stage-suggestions",
    request: { query: { limit: 25, offset: 25, status: "open" } },
  });
  assert.deepEqual(await owner.stageSuggestions.candidates(zone), { items: [] });
  assert.equal(calls.at(-1).path, `/fleet/zones/${zone}/stage-candidates`);
  await owner.stageSuggestions.suggest(zone, "  Koja ", null);
  assert.deepEqual(calls.at(-1), {
    path: "/fleet/stage-suggestions",
    request: { method: "POST", body: { zone_id: zone, name: "Koja", note: null } },
  });
  await owner.stageSuggestions.withdraw(id);
  assert.deepEqual(calls.at(-1), {
    path: `/fleet/stage-suggestions/${id}/withdraw`,
    request: { method: "POST", body: {} },
  });
  const before = calls.length;
  assert.throws(() => owner.stageSuggestions.candidates("../draft"));
  assert.throws(() => owner.stageSuggestions.withdraw("not-a-uuid"));
  assert.throws(() => owner.stageSuggestions.suggest(zone, "x".repeat(61), null));
  assert.throws(() => owner.stageSuggestions.suggest("not-a-uuid", "Koja", null));
  assert.equal(calls.length, before, "nothing invalid reaches the transport");
  const suggest = contracts.operations.find((operation) => operation.key === "stageSuggest");
  assert.throws(() =>
    contracts.validateMutationBody(suggest, { zone_id: zone, name: "Koja", tenant_id: zone }),
  );
});

test("the office's stage writes carry the version read, and a bad id, field or radius never leaves", async () => {
  const stageId = "00000000-0000-4000-8000-000000000a01";
  const stage = {
    id: stageId,
    name: "Kencom",
    aliases: ["Kencom House"],
    lat: -1.2858,
    lon: 36.8253,
    radius_m: 80,
    source: "customer",
    catalogue: null,
    stop_id: null,
    status: "active",
    version: 3,
    created_at: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-02T08:00:00Z",
    updated_by_name: "Ops",
  };
  const calls = [];
  const office = createOfficeServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(
        path === "/staff/stages" && !request.method ? { items: [stage], total: 1 } : stage,
      );
    },
  });
  const page = await office.stageNames.list({
    limit: 25,
    q: "ken",
    status: "active",
    near: { lat: -1.28, lon: 36.82 },
    withinM: 300,
  });
  assert.equal(page.total, 1);
  assert.deepEqual(calls.at(-1).request.query, {
    limit: 25,
    q: "ken",
    status: "active",
    near_lat: -1.28,
    near_lon: 36.82,
    within_m: 300,
  });
  const edit = {
    version: 3,
    name: "Kencom",
    aliases: [],
    lat: -1.2858,
    lon: 36.8253,
    radius_m: 90,
    reason: "wider",
  };
  await office.stageNames.update(stageId, edit);
  assert.deepEqual(calls.at(-1), {
    path: `/staff/stages/${stageId}`,
    request: { method: "PUT", body: edit },
  });
  await office.stageNames.setStatus(stageId, { version: 3, status: "retired", reason: "moved" });
  assert.deepEqual(calls.at(-1).request.body, { version: 3, status: "retired", reason: "moved" });
  const before = calls.length;
  const unversioned = { ...edit };
  delete unversioned.version;
  assert.throws(() => office.stageNames.update(stageId, unversioned));
  assert.throws(() => office.stageNames.update(stageId, { ...edit, radius_m: 900 }));
  assert.throws(() => office.stageNames.update("../stages", edit));
  assert.throws(() => office.stageNames.create({ ...unversioned, source: "owner" }));
  assert.throws(() =>
    office.stageNames.approve(stageId, { stage_id: null, name: "Koja", aliases: [], tenant: 1 }),
  );
  assert.throws(() =>
    office.stageNames.setSettings({ candidates_within_m: 10, radius_default_m: 100 }),
  );
  assert.equal(calls.length, before, "nothing invalid reaches the transport");
  for (const key of [
    "stageSuggestions",
    "stageSuggest",
    "stageSuggestionWithdraw",
    "stageCandidates",
    "staffStageSuggestions",
    "stageSuggestionApprove",
    "stageSuggestionReject",
    "stages",
    "stageCreate",
    "stage",
    "stageUpdate",
    "stageStatus",
    "stageHistory",
    "staffStageCandidates",
    "stageSettings",
    "stageSettingsSet",
  ]) {
    assert.ok(contracts.isOperationAvailable(key), key);
  }
});

test("other names are kept as the API keeps them, and a stage form is judged before it is sent", async () => {
  const { aliasesFrom, readStageForm, stageRefusal, suggestionStatusLabel, candidateLine } =
    await load("features/fleet/src/index.ts");
  assert.deepEqual(aliasesFrom(" Koja ,konja\n KOJA, , Moi  Avenue,Konja", "konja"), [
    "Koja",
    "Moi Avenue",
  ]);
  const form = {
    name: "  Archives ",
    aliases: "Archives Stage",
    lat: "-1.2849",
    lon: "36.8259",
    radius: "",
    reason: " conductors on Thika Road ",
  };
  assert.deepEqual(readStageForm(form, false), {
    ok: true,
    value: {
      name: "Archives",
      aliases: ["Archives Stage"],
      lat: -1.2849,
      lon: 36.8259,
      radius_m: null,
      reason: "conductors on Thika Road",
    },
  });
  assert.equal(readStageForm(form, true).ok, false, "an edit states its radius");
  for (const broken of [
    { name: " " },
    { lat: "91" },
    { lon: "east" },
    { lat: "0", lon: "0" },
    { radius: "900" },
    { radius: "12.5" },
    { reason: "  " },
    { aliases: Array.from({ length: 11 }, (_, index) => `Other ${index}`).join(",") },
  ]) {
    assert.equal(readStageForm({ ...form, ...broken }, false).ok, false, JSON.stringify(broken));
  }
  assert.match(stageRefusal("suggestion_open"), /Withdraw it/);
  assert.match(stageRefusal("version_conflict"), /Refresh/);
  assert.equal(stageRefusal("internal"), null);
  assert.equal(stageRefusal(null), null);
  assert.equal(suggestionStatusLabel("open"), "Waiting for Rada");
  assert.equal(
    candidateLine({
      kind: "catalogue",
      name: "Koja",
      distance_m: 40,
      covers: false,
      stop_id: "0003KJA",
      stage_id: null,
      catalogue: "nairobi-2019",
      aliases: [],
      lat: 0,
      lon: 0,
    }),
    "Koja, 40 m away (Digital Matatus 2019 stop 0003KJA)",
  );
});

test("sample mode: a fleet suggests a name, staff approve it, and the fleet sees the decision", async () => {
  const owner = createOwnerServices(createDemoTransport("owner"));
  const zones = await owner.positions.zones();
  const zone = zones.items.find((item) => item.name === "Westlands");
  const made = await owner.stageSuggestions.suggest(zone.id, "Sarit", "inbound from Waiyaki Way");
  assert.equal(made.status, "open");
  await assert.rejects(owner.stageSuggestions.suggest(zone.id, "Sarit Centre", null), {
    code: "suggestion_open",
  });
  const near = await owner.stageSuggestions.candidates(zones.items[0].id);
  assert.ok(near.items.some((item) => item.name === "Kencom" && item.kind === "stage"));

  const office = createOfficeServices(createDemoTransport("office"));
  const queue = await office.stageNames.queue({});
  assert.ok(queue.items.length > 0 && queue.items.every((item) => item.status === "open"));
  const waiting = queue.items[0];
  const approved = await office.stageNames.approve(waiting.id, {
    stage_id: null,
    name: waiting.name,
    aliases: ["Konja"],
    note: "confirmed by drivers",
  });
  assert.equal(approved.status, "approved");
  const stage = await office.stageNames.get(approved.stage_id);
  assert.equal(stage.source, "owner");
  await assert.rejects(
    office.stageNames.update(stage.id, {
      version: stage.version + 1,
      name: stage.name,
      aliases: [],
      lat: stage.lat,
      lon: stage.lon,
      radius_m: 90,
      reason: "stale",
    }),
    { code: "version_conflict" },
  );
  const retired = await office.stageNames.setStatus(stage.id, {
    version: stage.version,
    status: "retired",
    reason: "moved",
  });
  assert.equal(retired.version, stage.version + 1);
  const history = await office.stageNames.history(stage.id);
  assert.deepEqual(
    history.items.map((item) => item.change),
    ["retired", "approved"],
  );
  assert.equal((await office.stageNames.queue({ status: "approved" })).total, 1);
});
