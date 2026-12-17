import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
const load = (name) => import(pathToFileURL(`${process.env.RADA_CORE_BUILD}/${name}.mjs`).href);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const source = (file) => fs.readFileSync(path.join(root, file), "utf8");
const { ApiClient, ApiError, READ_RETRY_DELAYS_MS, retryDelay } = await load("client");
const { endsSession, forgetsDevice, keepsSignedIn } = await load("nativeRestore");
const { SessionManager } = await load("session");
const { accountKindLabel, formatMoney, operatingDay, parseMoney, paymentTargetLabel, tripStatus } =
  await load("format");
const { imageMime, MAX_IMAGE_BYTES } = await load("images");
const {
  clientHeaders,
  clientIpSignature,
  isLoopbackApi,
  OriginRejected,
  requireSameOrigin,
  readJsonBody,
} = await load("guards");
const { tripCovering } = await load("tripCover");
const { noiseChoice, noiseKindLabel, noiseRunLine, noiseShown, shownWord } = await load("noise");
const { journeyLine, partialReasons, tripEnd } = await load("tripJourney");
const { usualTripAt } = await load("norms");
const { auditActionFilter, auditDetails } = await load("audit");
const { pageBounds } = await load("reports");
const { ALERT_RULE_FIELDS, alertRuleChange, alertRuleDrafts, alertRuleRefusal, alertRuleValue } =
  await load("alertRules");
const { contentSecurityPolicy, mapStyleOrigin, DEFAULT_MAP_STYLE_URL } = await load("csp");
const { serverConfig } = await load("bffConfig");
const { handleMapStyle, ownMapStyle } = await load("mapStyle");
const { stageFeatures } = await load("mapData");
const json = (value, status = 200, headers = {}) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "content-type": "application/json",
      ...headers,
    },
  });
const identity = {
  parse: (value) => value,
};
const baseUrl = "https://api.example.invalid";
const pair = (suffix = "a", id = "00000000-0000-4000-8000-000000000001") => ({
  access_token: `rada_at_${suffix.repeat(43)}`,
  refresh_token: `rada_rt_${suffix.repeat(43)}`,
  expires_in: 900,
  session_id: id,
  kind: "mobile",
  token_type: "Bearer",
  new_device: false,
});
const codecs = {
  pair: identity,
  session: {
    safeParse: (value) =>
      value?.version === 1 && value.pair && Number.isFinite(value.accessExpiresAt)
        ? {
            success: true,
            data: value,
          }
        : {
            success: false,
          },
  },
};

function vault(initial = null) {
  let value = initial;

  return {
    read: async () => value,
    write: async (next) => {
      value = next;
    },
    clear: async () => {
      value = null;
    },
    peek: () => value,
  };
}

function waitingFetch(_url, init) {
  return new Promise((_, reject) => {
    const abort = () =>
      reject(
        Object.assign(new Error("Aborted"), {
          name: "AbortError",
        }),
      );
    if (init.signal.aborted) {
      abort();
    } else {
      init.signal.addEventListener("abort", abort, {
        once: true,
      });
    }
  });
}
test("without a fetchImpl the client calls the global fetch unbound, as a browser requires", async (t) => {
  const real = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = real;
  });
  globalThis.fetch = function (input) {
    if (this !== undefined && this !== globalThis) {
      throw new TypeError("Failed to execute 'fetch' on 'Window': Illegal invocation");
    }

    return Promise.resolve(json({ url: String(input) }));
  };
  const http = new ApiClient({
    baseUrl,
  });
  assert.deepEqual(await http.request("/auth/status", identity), {
    url: `${baseUrl}/auth/status`,
  });
});
test("API errors preserve the nested code, support reference and retry hint", async () => {
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      json(
        {
          error: {
            code: "rate_limited",
            status: 429,
            request_id: "reference123",
          },
        },
        429,
        {
          "retry-after": "30",
        },
      ),
  });
  await assert.rejects(
    http.request("/me", identity),
    (error) =>
      error instanceof ApiError &&
      error.status === 429 &&
      error.code === "rate_limited" &&
      error.requestId === "reference123" &&
      error.retryAfter === 30,
  );
});
test("a refusal the person can put right shows no reference, though telemetry keeps the request id", async () => {
  for (const [status, code] of [
    [400, "invalid"],
    [401, "invalid_code"],
    [403, "permission_denied"],
    [404, "not_found"],
    [409, "stale_version"],
    [422, "invalid"],
    [429, "too_many_attempts"],
  ]) {
    const http = new ApiClient({
      baseUrl,
      fetchImpl: async () =>
        json(
          {
            error: {
              code,
              status,
              request_id: "reference123",
            },
          },
          status,
        ),
    });
    await assert.rejects(
      http.request("/me", identity),
      (error) => error.requestId === "reference123" && error.reference === null,
      `${status} ${code}`,
    );
  }
});
test("a broken server and an unreadable answer both show the reference support can look up", async () => {
  const broken = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      json(
        {
          error: {
            code: "internal",
            status: 500,
            request_id: "reference123",
          },
        },
        500,
      ),
  });
  await assert.rejects(
    broken.request("/me", identity),
    (error) => error.status === 500 && error.reference === "reference123",
  );
  const unreadable = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      new Response("{", {
        headers: {
          "content-type": "application/json",
          "x-request-id": "reference123",
        },
      }),
  });
  await assert.rejects(
    unreadable.request("/me", identity),
    (error) =>
      error.status === 502 &&
      error.outcome === "invalid_response" &&
      error.reference === "reference123",
  );
  assert.equal(
    new ApiError(502, "response_too_large", "reference123", "invalid_response").reference,
    "reference123",
  );
});
test("an unconfirmed write shows its reference, because the server broke part way through", async () => {
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      json(
        {
          error: {
            code: "internal",
            status: 503,
            request_id: "reference123",
          },
        },
        503,
      ),
  });
  await assert.rejects(
    http.request("/me/pin", identity, {
      method: "POST",
      body: {},
    }),
    (error) => error.outcome === "unknown" && error.reference === "reference123",
  );
});
test("a call that never reached Rada has no reference to show", async () => {
  const http = new ApiClient({
    baseUrl,
    timeoutMs: 10,
    fetchImpl: waitingFetch,
  });
  await assert.rejects(
    http.request("/me", identity),
    (error) =>
      error.code === "request_timeout" && error.requestId === null && error.reference === null,
  );
});
test("every error surface a person reads asks the client for the reference, never the request id", () => {
  const surfaces = [
    "packages/ui-web/src",
    "packages/ui-native/src",
    "apps/web/office/src",
    "apps/web/owner/src",
    "apps/mobile/owner/src",
  ].flatMap((directory) =>
    fs
      .readdirSync(path.join(root, directory), {
        recursive: true,
      })
      .filter((name) => /\.tsx?$/.test(name))
      .map((name) => path.join(directory, name)),
  );
  assert.ok(surfaces.length > 60, "the web and shared error surfaces were not found");
  for (const file of surfaces) {
    assert.doesNotMatch(
      source(file),
      /\brequestId\b/,
      `${file} reads the request id; a person is shown error.reference instead`,
    );
  }
  assert.match(source("packages/ui-web/src/hooks.ts"), /reference: error\.reference,/);
  assert.match(source("packages/ui-native/src/auth.tsx"), /error\.reference \? `\\nReference: /);
  assert.match(source("apps/mobile/owner/src/auth/ui.tsx"), /error\.reference \? `\\nReference: /);
});
test("a refused field keeps the rule the API named, and a malformed field entry is dropped", async () => {
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      json(
        {
          error: {
            code: "invalid",
            status: 400,
            request_id: "reference123",
            fields: [
              { path: "body.text", type: "phone_shaped" },
              { path: "body.version", type: "<script>" },
              { path: "body text", type: "number" },
              "body.text",
            ],
          },
        },
        400,
      ),
  });
  await assert.rejects(
    http.request("/staff/sms-wordings/identity.invite", identity, {
      method: "PUT",
      body: { text: "Rada", version: 1 },
    }),
    (error) =>
      error instanceof ApiError &&
      error.code === "invalid" &&
      error.fields.length === 1 &&
      error.fieldRule("body.text") === "phone_shaped" &&
      error.fieldRule("body.version") === null,
  );
  assert.deepEqual(new ApiError(400, "invalid").fields, []);
});
test("a refused SMS wording write reads in plain words", () => {
  assert.match(new ApiError(409, "stale_version").message, /changed this wording/);
  assert.match(new ApiError(403, "guarded_writes_off").message, /security notice/);
  assert.match(new ApiError(403, "staff_untrusted").message, /first 72 hours/);
});
test("a refused sign-in names what was refused, and only an ended session reads as one", () => {
  const words = (status, code, retryAfter = null) =>
    new ApiError(status, code, null, "rejected", retryAfter).message;
  assert.match(words(401, "invalid_credentials"), /email or password is not right/);
  assert.match(words(401, "sign_in_expired"), /code has expired. Start again/);
  assert.match(words(401, "sign_in_closed"), /Too many wrong codes.*Start again/);
  assert.match(words(401, "unauthenticated"), /no longer signed in/);
  for (const code of [
    "invalid_credentials",
    "sign_in_expired",
    "sign_in_closed",
    "some_new_code",
  ]) {
    assert.doesNotMatch(words(401, code), /session|no longer signed in/i, code);
  }
  assert.match(words(429, "too_many_attempts", 900), /wrong tries. Try again in 15 minutes/);
  assert.doesNotMatch(words(429, "too_many_attempts", 900), /code/);
  assert.match(words(429, "rate_limited", 45), /Try again in 45 s/);
});
test("an error without its own sentence claims no cause", () => {
  assert.match(new ApiError(409, "version_conflict").message, /This item changed/);
  assert.doesNotMatch(new ApiError(409, "user_disabled").message, /item changed/);
  assert.match(new ApiError(403, "permission_denied").message, /do not have permission/);
  assert.doesNotMatch(new ApiError(403, "same_approver").message, /do not have permission/);
  assert.match(new ApiError(400, "note_invalid").message, /Check your entries/);
  assert.doesNotMatch(new ApiError(400, "method_unknown").message, /Check your entries/);
  assert.match(new ApiError(500, "internal").message, /not something you did/);
});
test("a phone or browser with no connection is told so, not that Rada is down", () => {
  const read = new ApiError(503, "network_unavailable", null, "unavailable").message;
  const write = new ApiError(503, "network_unavailable", null, "unknown").message;
  assert.match(read, /Check your internet connection and try again/);
  assert.match(write, /reload to see whether this went through/);
  assert.doesNotMatch(read + write, /unavailable/);
  assert.match(
    new ApiError(503, "email_unavailable", null, "unknown").message,
    /could not send the email\. The problem is on our side/,
  );
  assert.doesNotMatch(new ApiError(400, "email_undeliverable").message, /could not deliver/);
});
test("a refused super admin change says to add another super first", () => {
  assert.match(new ApiError(409, "last_super").message, /last active super admin/);
});
test("a refused payment assignment reads as what to do next, and an unconfirmed one never as a refusal", () => {
  assert.match(new ApiError(409, "payment_time_outside_trip").message, /Choose another trip/);
  assert.match(new ApiError(409, "payment_state").message, /no longer unmatched/);
  assert.match(new ApiError(404, "payment_not_found").message, /Reload the list/);
  assert.match(new ApiError(404, "trip_not_found").message, /Choose another trip/);
  assert.match(
    new ApiError(504, "payment_state", null, "unknown").message,
    /could not be confirmed/,
  );
});
test("a trip is preselected only when it alone was under way at the payment's time", () => {
  const trip = (id, started_at, ended_at) => ({ id, started_at, ended_at });
  const morning = trip("a", "2026-10-30T06:00:00+03:00", "2026-10-30T07:00:00+03:00");
  const noon = trip("b", "2026-10-30T12:00:00+03:00", "2026-10-30T13:00:00+03:00");
  const live = trip("c", "2026-10-30T15:00:00+03:00", null);
  const trips = [live, noon, morning];
  assert.equal(tripCovering(trips, "2026-10-30T06:30:00+03:00"), morning);
  assert.equal(tripCovering(trips, "2026-10-30T07:00:00+03:00"), morning);
  assert.equal(tripCovering(trips, "2026-10-30T03:00:00Z"), morning);
  assert.equal(tripCovering(trips, "2026-10-30T16:00:00+03:00"), live);
  assert.equal(tripCovering(trips, "2026-10-30T09:00:00+03:00"), null);
  assert.equal(tripCovering(trips, "2026-10-30T05:59:59+03:00"), null);
  const otherVehicle = trip("d", "2026-10-30T06:15:00+03:00", "2026-10-30T06:45:00+03:00");
  assert.equal(tripCovering([...trips, otherVehicle], "2026-10-30T06:30:00+03:00"), null);
  assert.equal(tripCovering([], "2026-10-30T06:30:00+03:00"), null);
});
test("a closed trip without an end zone reads as outside the zones, never in progress", () => {
  const ended = "2026-10-30T07:00:00+03:00";
  assert.equal(tripEnd({ end_zone: "Kencom", ended_at: ended }), "Kencom");
  assert.equal(tripEnd({ end_zone: null, ended_at: ended }), "Outside named zones");
  assert.equal(tripEnd({ end_zone: null, ended_at: null }), "In progress");
});
test("a journey shows each place once, even when via already holds the start and the end", () => {
  const via = ["Ngong Bus Terminus", "Naivas/Vet", "Kencom"];
  assert.equal(
    journeyLine("Ngong Bus Terminus", via, "Kencom"),
    "Ngong Bus Terminus → Naivas/Vet → Kencom",
  );
  assert.equal(
    journeyLine("Ngong Bus Terminus", ["Naivas/Vet"], "Kencom"),
    "Ngong Bus Terminus → Naivas/Vet → Kencom",
  );
  assert.equal(
    journeyLine("Ngong Bus Terminus", via.slice(0, 2)),
    "Ngong Bus Terminus → Naivas/Vet",
  );
  assert.equal(
    journeyLine("Kencom", ["Kencom", "Odeon", "Kencom"], "Kencom"),
    "Kencom → Odeon → Kencom",
  );
  assert.equal(journeyLine(null, [], "In progress"), "Unknown start → In progress");
});
test("a partial trip says why in plain words, one line per recorded reason", () => {
  const judged = (reasons, more = {}) => ({
    reasons,
    start_zone: "Ngong Bus Terminus",
    end_zone: "Kencom",
    checkpoints_passed: 5,
    checkpoints_total: 8,
    ...more,
  });
  assert.deepEqual(partialReasons(judged([])), []);
  assert.deepEqual(partialReasons(judged(["low_checkpoints", "missing_last_checkpoint"])), [
    "Passed 5 of 8 checkpoints in order",
    "Reached Kencom but not by the route's last checkpoint",
  ]);
  assert.deepEqual(partialReasons(judged(["returned_to_origin"])), [
    "Came back to Ngong Bus Terminus",
  ]);
  assert.deepEqual(partialReasons(judged(["off_route_end"], { end_zone: "Odeon" })), [
    "Ended at Odeon, which none of the routes from Ngong Bus Terminus ends at",
  ]);
  assert.deepEqual(
    partialReasons(
      judged(["missing_last_checkpoint", "low_checkpoints"], {
        end_zone: null,
        checkpoints_passed: null,
      }),
    ),
    [
      "Did not pass the route's last checkpoint",
      "Passed too few of the route's checkpoints in order",
    ],
  );
  assert.deepEqual(
    partialReasons(judged(["timeout", "gap", "too_short", "too_long", "km_out_of_range"])).length,
    5,
  );
});
test("a malformed successful response fails closed at the decoder", async () => {
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      json({
        injected: true,
      }),
  });
  await assert.rejects(
    http.request("/me", {
      parse() {
        throw new Error("shape");
      },
    }),
    (error) => error.code === "invalid_response" && error.outcome === "invalid_response",
  );
});
test("responses without a declared length are cancelled when they exceed the byte limit", async () => {
  let cancelled = false;
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array(2_097_153));
    },
    cancel() {
      cancelled = true;
    },
  });
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      new Response(body, {
        headers: {
          "content-type": "application/json",
          "x-request-id": "reference123",
        },
      }),
  });
  await assert.rejects(
    http.request("/reports", identity),
    (error) => error.code === "response_too_large" && error.requestId === "reference123",
  );
  assert.equal(cancelled, true);
});
test("invalid UTF-8 is a contract failure with its original request reference", async () => {
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      new Response(new Uint8Array([255, 255]), {
        headers: {
          "content-type": "application/json",
          "x-request-id": "reference123",
        },
      }),
  });
  await assert.rejects(
    http.request("/me", identity),
    (error) =>
      error.status === 502 &&
      error.outcome === "invalid_response" &&
      error.requestId === "reference123",
  );
});
test("an unconfirmed write has unknown outcome and is sent only once", async () => {
  let calls = 0;
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () => {
      calls += 1;

      return json({});
    },
  });
  await assert.rejects(
    http.request(
      "/payments",
      {
        parse() {
          throw new Error("shape");
        },
      },
      {
        method: "POST",
        body: {},
      },
    ),
    (error) => error.outcome === "unknown",
  );
  assert.equal(calls, 1);
});
test("read deadlines cancel a stalled dependency", async () => {
  const http = new ApiClient({
    baseUrl,
    timeoutMs: 10,
    fetchImpl: waitingFetch,
  });
  await assert.rejects(
    http.request("/me", identity),
    (error) =>
      error.code === "request_timeout" && error.status === 504 && error.outcome === "unavailable",
  );
});
test("write deadlines never retry and never report confirmed failure", async () => {
  let calls = 0;
  const http = new ApiClient({
    baseUrl,
    timeoutMs: 10,
    fetchImpl: (...args) => {
      calls += 1;

      return waitingFetch(...args);
    },
  });
  await assert.rejects(
    http.request("/payments", identity, {
      method: "POST",
      body: {},
    }),
    (error) => error.outcome === "unknown",
  );
  assert.equal(calls, 1);
});
test("a read dropped in transit is tried again, and a write dropped in transit is sent once", async () => {
  let reads = 0;
  const flaky = new ApiClient({
    baseUrl,
    fetchImpl: async () => {
      reads += 1;
      if (reads === 1) {
        throw new TypeError("Network request failed");
      }

      return json({ ok: true });
    },
  });
  assert.deepEqual(await flaky.request("/me", identity), { ok: true });
  assert.equal(reads, 2);
  let writes = 0;
  const dropped = new ApiClient({
    baseUrl,
    fetchImpl: async () => {
      writes += 1;
      throw new TypeError("Network request failed");
    },
  });
  await assert.rejects(
    dropped.request("/auth/pin/verify", identity, { method: "POST", body: {} }),
    (error) => error.code === "network_unavailable" && error.outcome === "unknown",
  );
  assert.equal(writes, 1);
});
test("a gateway page while the API restarts is waited out; a refusal or a server fault is not", async () => {
  let calls = 0;
  const restarting = new ApiClient({
    baseUrl,
    fetchImpl: async () => {
      calls += 1;

      return calls < 3
        ? new Response("<html>502 Bad Gateway</html>", {
            status: 502,
            headers: { "content-type": "text/html" },
          })
        : json({ ok: true });
    },
  });
  assert.deepEqual(await restarting.request("/trips", identity), { ok: true });
  assert.equal(calls, 3);
  for (const [status, code] of [
    [429, "rate_limited"],
    [429, "budget_exhausted"],
    [500, "internal"],
    [401, "unauthenticated"],
  ]) {
    let sent = 0;
    const refused = new ApiClient({
      baseUrl,
      fetchImpl: async () => {
        sent += 1;

        return json({ error: { code, status, request_id: "reference123" } }, status);
      },
    });
    await assert.rejects(refused.request("/trips", identity), (error) => error.code === code);
    assert.equal(sent, 1, `${status} ${code} was repeated`);
  }
  const down = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      new Response("<html>502 Bad Gateway</html>", {
        status: 502,
        headers: { "content-type": "text/html" },
      }),
  });
  await assert.rejects(
    down.request("/trips", identity),
    (error) => error.status === 502 && error.outcome === "rejected" && error.code === "http_error",
  );
});
test("a stalled read gets one more deadline, never a third", async () => {
  let calls = 0;
  const http = new ApiClient({
    baseUrl,
    timeoutMs: 10,
    fetchImpl: (...args) => {
      calls += 1;

      return waitingFetch(...args);
    },
  });
  await assert.rejects(http.request("/me", identity), (error) => error.code === "request_timeout");
  assert.equal(calls, 2);
});
test("the deadline starts once the headers are ready, so a slow session renewal does not eat it", async () => {
  const http = new ApiClient({
    baseUrl,
    timeoutMs: 20,
    getHeaders: () => new Promise((resolve) => setTimeout(() => resolve({}), 60)),
    fetchImpl: async () => json({ ok: true }),
  });
  assert.deepEqual(await http.request("/me", identity), { ok: true });
});
test("cancelling while a read waits to try again stops it", async () => {
  const controller = new AbortController();
  let calls = 0;
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () => {
      calls += 1;
      setTimeout(() => controller.abort(), 5);
      throw new TypeError("Network request failed");
    },
  });
  await assert.rejects(http.request("/me", identity, { signal: controller.signal }), {
    name: "AbortError",
  });
  assert.equal(calls, 1);
});
test("a read is repeated at most twice, a timeout once, and never after a refusal", () => {
  const outage = new ApiError(503, "network_unavailable", null, "unavailable");
  const stalled = new ApiError(504, "request_timeout", null, "unavailable");
  assert.equal(READ_RETRY_DELAYS_MS.length, 2);
  assert.equal(retryDelay(outage, 0), READ_RETRY_DELAYS_MS[0]);
  assert.equal(retryDelay(outage, 1), READ_RETRY_DELAYS_MS[1]);
  assert.equal(retryDelay(outage, 2), null);
  assert.equal(retryDelay(stalled, 0), READ_RETRY_DELAYS_MS[0]);
  assert.equal(retryDelay(stalled, 1), null);
  assert.equal(retryDelay(new ApiError(503, "http_error", null, "rejected", 60), 0), null);
  assert.equal(
    retryDelay(new ApiError(502, "invalid_response", null, "invalid_response"), 0),
    null,
  );
  assert.equal(retryDelay(new ApiError(429, "rate_limited"), 0), null);
  assert.equal(retryDelay(new Error("not an API failure"), 0), null);
});
test("a re-read with no answer keeps the owner signed in; a refusal does not", () => {
  for (const kept of [
    new ApiError(503, "network_unavailable", null, "unavailable"),
    new ApiError(504, "request_timeout", null, "unavailable"),
    new ApiError(503, "network_unavailable", null, "unknown"),
    new ApiError(502, "http_error"),
    new ApiError(429, "budget_exhausted"),
  ]) {
    assert.equal(keepsSignedIn(kept), true, kept.code);
  }
  for (const ended of [
    new ApiError(401, "unauthenticated"),
    new ApiError(403, "wrong_app"),
    new ApiError(403, "device_mismatch"),
    new Error("storage"),
  ]) {
    assert.equal(keepsSignedIn(ended), false, ended.message);
  }
  assert.equal(endsSession(new ApiError(401, "unauthenticated")), true);
  assert.equal(endsSession(new ApiError(401, "session_storage_failed")), true);
  assert.equal(endsSession(new ApiError(401, "session_changed")), false);
  assert.equal(endsSession(new ApiError(401, "logout_pending")), false);
  assert.equal(endsSession(new ApiError(403, "permission_denied")), false);
  assert.equal(endsSession(new ApiError(503, "network_unavailable", null, "unavailable")), false);
  assert.equal(forgetsDevice(new ApiError(503, "network_unavailable", null, "unknown")), false);
});
test("the daily allowance refusal says when access returns", () => {
  assert.match(new ApiError(429, "budget_exhausted").message, /next operating day/);
});
test("caller cancellation stays distinct from a service outage", async () => {
  const controller = new AbortController();
  const http = new ApiClient({
    baseUrl,
    fetchImpl: waitingFetch,
  });
  const pending = http.request("/me", identity, {
    signal: controller.signal,
  });
  controller.abort();
  await assert.rejects(pending, {
    name: "AbortError",
  });
});
test("unsafe origins and credential-bearing base URLs are rejected", () => {
  for (const url of [
    "//evil.example",
    "http://api.example.invalid",
    "https://user:secret@api.example.invalid",
    "https://api.example.invalid/?token=x",
  ]) {
    assert.throws(
      () =>
        new ApiClient({
          baseUrl: url,
        }),
    );
  }
  assert.doesNotThrow(
    () =>
      new ApiClient({
        baseUrl: "http://localhost:8000",
        allowInsecureLocalhost: true,
      }),
  );
});
test("encoded traversal and foreign-origin paths never reach fetch", async () => {
  let calls = 0;
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () => {
      calls += 1;

      return json({});
    },
  });
  for (const path of [
    "//evil.example",
    "/%2e%2e/me",
    "/%252e%252e/me",
    "/%2f%2fevil",
    "/me?token=x",
  ]) {
    await assert.rejects(http.request(path, identity));
  }
  assert.equal(calls, 0);
});
test("zero-content mutation responses are accepted without JSON parsing", async () => {
  const http = new ApiClient({
    baseUrl,
    fetchImpl: async () =>
      new Response(null, {
        status: 204,
      }),
  });
  assert.equal(
    await http.request(
      "/sessions/one",
      {
        parse: (value) => {
          assert.equal(value, undefined);

          return value;
        },
      },
      {
        method: "DELETE",
      },
    ),
    undefined,
  );
});
test("concurrent expired-session reads use one refresh rotation", async () => {
  const store = vault({
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  });
  let rotations = 0;
  const auth = {
    request: async (_path, decoder) => {
      rotations += 1;
      await Promise.resolve();

      return decoder.parse(pair("b"));
    },
  };
  const manager = new SessionManager(store, auth, codecs, () => 1000);
  const values = await Promise.all(
    Array.from(
      {
        length: 12,
      },
      () => manager.headers(),
    ),
  );
  assert.equal(rotations, 1);
  assert.equal(values[0].Authorization, `Bearer ${pair("b").access_token}`);
  assert.equal(store.peek().accessExpiresAt, 901000);
});
test("a confirmed temporary refresh failure preserves the existing session", async () => {
  const original = {
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  };
  const store = vault(original);
  const manager = new SessionManager(
    store,
    {
      request: async () => {
        throw new ApiError(503, "unavailable");
      },
    },
    codecs,
    () => 1000,
  );
  await assert.rejects(manager.headers(), (error) => error.status === 503);
  assert.equal(store.peek(), original);
});
test("an uncertain rotating refresh cannot reuse the old token", async () => {
  const store = vault({
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  });
  const manager = new SessionManager(
    store,
    {
      request: async () => {
        throw new ApiError(504, "request_timeout", null, "unknown");
      },
    },
    codecs,
    () => 1000,
  );
  await assert.rejects(manager.headers());
  assert.equal(store.peek(), null);
});
test("a refresh result for a different session is rejected", async () => {
  const store = vault({
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  });
  const manager = new SessionManager(
    store,
    {
      request: async () => pair("b", "00000000-0000-4000-8000-000000000002"),
    },
    codecs,
    () => 1000,
  );
  await assert.rejects(manager.headers(), (error) => error.code === "invalid_response");
  assert.equal(store.peek(), null);
});
test("corrupt persisted session state cannot grant a request header", async () => {
  const store = vault({
    version: 99,
    access_token: "not-a-session",
  });
  const manager = new SessionManager(
    store,
    {
      request: async () => assert.fail("network must not run"),
    },
    codecs,
    () => 1000,
  );
  await assert.rejects(manager.headers(), (error) => error.status === 401);
  assert.equal(store.peek(), null);
});
test("a late refresh cannot overwrite a newer sign-in", async () => {
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  let started;
  const observed = new Promise((resolve) => {
    started = resolve;
  });
  const store = vault({
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  });
  const manager = new SessionManager(
    store,
    {
      request: async () => {
        started();
        await gate;

        return pair("b");
      },
    },
    codecs,
    () => 1000,
  );
  const old = manager.headers();
  await observed;
  const next = pair("c", "00000000-0000-4000-8000-000000000003");
  await manager.accept(next);
  release();
  await assert.rejects(old, (error) => error.code === "session_changed");
  assert.equal(store.peek().pair.session_id, next.session_id);
});
test("locking during rotation keeps the rotated session locked", async () => {
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  let started;
  const observed = new Promise((resolve) => {
    started = resolve;
  });
  const store = vault({
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  });
  const manager = new SessionManager(
    store,
    {
      request: async () => {
        started();
        await gate;

        return pair("b");
      },
    },
    codecs,
    () => 1000,
  );
  const old = manager.headers();
  await observed;
  await manager.lock();
  release();
  await assert.rejects(old, (error) => error.code === "logout_pending");
  assert.equal(store.peek().locked, true);
});
test("a slow vault write cannot restore an older session after a new sign-in", async () => {
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  let started;
  const observed = new Promise((resolve) => {
    started = resolve;
  });
  let value = {
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  };
  const store = {
    read: async () => value,
    clear: async () => {
      value = null;
    },
    write: async (next) => {
      if (next.pair.access_token === pair("b").access_token) {
        started();
        await gate;
      }
      value = next;
    },
  };
  const manager = new SessionManager(
    store,
    {
      request: async () => pair("b"),
    },
    codecs,
    () => 1000,
  );
  const old = manager.headers();
  await observed;
  const next = pair("c", "00000000-0000-4000-8000-000000000003");
  const accepting = manager.accept(next);
  release();
  await accepting;
  await assert.rejects(old, (error) => error.code === "session_changed");
  assert.equal(value.pair.session_id, next.session_id);
});
test("locking while a vault write is in progress retains the rotated refresh token", async () => {
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  let started;
  const observed = new Promise((resolve) => {
    started = resolve;
  });
  let value = {
    version: 1,
    pair: pair(),
    accessExpiresAt: 1,
  };
  const store = {
    read: async () => value,
    clear: async () => {
      value = null;
    },
    write: async (next) => {
      if (next.pair.access_token === pair("b").access_token && !next.locked) {
        started();
        await gate;
      }
      value = next;
    },
  };
  const manager = new SessionManager(
    store,
    {
      request: async () => pair("b"),
    },
    codecs,
    () => 1000,
  );
  const old = manager.headers();
  await observed;
  const locking = manager.lock();
  release();
  await locking;
  await assert.rejects(old, (error) => error.code === "logout_pending");
  assert.equal(value.locked, true);
  assert.equal(value.pair.refresh_token, pair("b").refresh_token);
});
test("uncertain revocation locks access until a later confirmed response", async () => {
  const store = vault({
    version: 1,
    pair: pair(),
    accessExpiresAt: 100000,
  });
  let failed = true;
  const manager = new SessionManager(
    store,
    {
      request: async () => {
        if (failed) {
          throw new ApiError(503, "network_unavailable", null, "unknown");
        }
        throw new ApiError(404, "not_found");
      },
    },
    codecs,
    () => 1000,
  );
  await assert.rejects(manager.revokeCurrent());
  assert.equal(store.peek().locked, true);
  await assert.rejects(manager.headers(), (error) => error.code === "logout_pending");
  failed = false;
  await manager.revokeCurrent();
  assert.equal(store.peek(), null);
});
test("money parsing uses exact integer cents and respects API limits", () => {
  assert.equal(parseMoney("0.01"), 1);
  assert.equal(parseMoney("1234.56"), 123456);
  assert.equal(parseMoney("100000000000.00"), 10 ** 13);
  for (const text of ["-1", "1e3", "1.001", "100000000000.01", "<script>", ""]) {
    assert.equal(parseMoney(text), null);
  }
  assert.equal(formatMoney(null), "Not available");
  assert.notEqual(formatMoney(0), "Not available");
});
test("the operating day turns over at 03:00 Nairobi, not at midnight", () => {
  assert.equal(operatingDay(new Date("2026-10-28T23:59:00Z")), "2026-10-28");
  assert.equal(operatingDay(new Date("2026-10-29T00:00:00Z")), "2026-10-29");
  assert.equal(operatingDay(new Date("2026-10-29T20:30:00Z")), "2026-10-29");
});
test("account kinds and payment targets read as words, never as raw enum values", () => {
  assert.equal(accountKindLabel("staff"), "Staff account");
  assert.equal(accountKindLabel("owner_user"), "Owner account");
  assert.equal(accountKindLabel("technician"), "Technician account");
  assert.equal(accountKindLabel("support_grant"), "Support access");
  assert.equal(accountKindLabel("future_kind"), "Not available");
  assert.equal(paymentTargetLabel("till", "524001"), "Till number 524001");
  assert.equal(paymentTargetLabel("paybill", "400200"), "Paybill number 400200");
  assert.equal(paymentTargetLabel(null, "524001"), "524001");
  assert.equal(paymentTargetLabel("till", null), "Not set");
  assert.equal(paymentTargetLabel(null, null), "Not set");
});
test("a trip's status reads as the owner's word, done as Completed and short as Partial", () => {
  assert.deepEqual(tripStatus("done"), { label: "Completed", tone: "positive" });
  assert.deepEqual(tripStatus("short"), { label: "Partial", tone: "warning" });
  assert.deepEqual(tripStatus("live"), { label: "Live", tone: "positive" });
  assert.deepEqual(tripStatus("stale_close"), { label: "stale_close", tone: "neutral" });
  assert.deepEqual(tripStatus("constructor"), { label: "constructor", tone: "neutral" });
});
test("image evidence rejects disguised content and oversized files", () => {
  assert.equal(imageMime(new Uint8Array([255, 216, 255, 0])), "image/jpeg");
  assert.equal(imageMime(new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])), "image/png");
  assert.equal(imageMime(new TextEncoder().encode("<script>not-an-image</script>")), null);
  assert.equal(imageMime(new Uint8Array(MAX_IMAGE_BYTES + 1)), null);
});
test("BFF mutations require an exact origin and the browser client header", () => {
  const origin = "https://rada.example.invalid";
  const request = (headers) =>
    new Request(`${origin}/api/action`, {
      method: "POST",
      headers,
    });
  assert.doesNotThrow(() =>
    requireSameOrigin(
      request({
        origin,
        "x-rada-client": "web",
        "sec-fetch-site": "same-origin",
      }),
      origin,
    ),
  );
  for (const [headers, detail] of [
    [
      { origin: "https://evil.example", "x-rada-client": "web" },
      { check: "origin", origin_seen: "other", fetch_site: "absent" },
    ],
    [{ "x-rada-client": "web" }, { check: "origin", origin_seen: "absent", fetch_site: "absent" }],
    [
      { origin: "null", "x-rada-client": "web", "sec-fetch-site": "cross-site" },
      { check: "origin", origin_seen: "null", fetch_site: "cross-site" },
    ],
    [{ origin }, { check: "client_header", origin_seen: "expected", fetch_site: "absent" }],
    [
      { origin, "x-rada-client": "web", "sec-fetch-site": "cross-site" },
      { check: "fetch_site", origin_seen: "expected", fetch_site: "cross-site" },
    ],
    [
      { origin, "x-rada-client": "web", "sec-fetch-site": "same-site" },
      { check: "fetch_site", origin_seen: "expected", fetch_site: "same-site" },
    ],
    [
      { origin, "x-rada-client": "web", "sec-fetch-site": "evil.example/<script>" },
      { check: "fetch_site", origin_seen: "expected", fetch_site: "other" },
    ],
  ]) {
    assert.throws(
      () => requireSameOrigin(request(headers), origin),
      (error) => {
        assert.ok(error instanceof OriginRejected);
        assert.ok(error instanceof ApiError);
        assert.equal(error.status, 403);
        assert.equal(error.code, "origin_rejected");
        assert.deepEqual(error.logDetail, detail);

        return true;
      },
    );
  }
});
test("BFF reaches the API over plain HTTP only on a loopback address", () => {
  for (const url of ["http://127.0.0.1:8000", "http://[::1]:8000"]) {
    assert.equal(isLoopbackApi(url), true, url);
    assert.doesNotThrow(
      () => new ApiClient({ baseUrl: url, allowInsecureLocalhost: isLoopbackApi(url) }),
    );
  }
  for (const url of [
    "http://localhost:8000",
    "http://127.0.0.1.evil.example:8000",
    "http://api.example.invalid",
    "https://127.0.0.1:8000",
    "not a url",
  ]) {
    assert.equal(isLoopbackApi(url), false, url);
  }
  assert.throws(
    () =>
      new ApiClient({
        baseUrl: "http://api.example.invalid",
        allowInsecureLocalhost: isLoopbackApi("http://api.example.invalid"),
      }),
  );
});
test("BFF forwards the client address Caddy set and the browser's user agent", async () => {
  const agent = `Mozilla/5.0 ${"x".repeat(300)}`;
  let sent;
  const http = new ApiClient({
    baseUrl: "http://127.0.0.1:8000",
    allowInsecureLocalhost: true,
    getHeaders: async () =>
      clientHeaders(new Headers({ "x-real-ip": " 203.0.113.7 ", "user-agent": agent })),
    fetchImpl: async (_url, init) => {
      sent = new Headers(init.headers);

      return json({});
    },
  });
  await http.request("/me", identity);
  assert.equal(sent.get("x-real-ip"), "203.0.113.7");
  assert.equal(sent.get("user-agent"), agent.slice(0, 200));
  assert.deepEqual(clientHeaders(new Headers({ "x-real-ip": "2001:db8::1" })), {
    "X-Real-IP": "2001:db8::1",
  });
  for (const ip of ["203.0.113.7, 198.51.100.1", "evil", "", "999.1.1.1"]) {
    assert.deepEqual(clientHeaders(new Headers({ "x-real-ip": ip })), {}, ip);
  }
  assert.deepEqual(clientHeaders(new Headers()), {});
});
const CLIENT_IP_KEY = "k".repeat(32);
const CLIENT_IP_NOW = 1_793_000_000_123;
const withEnv = (vars, run) => {
  const saved = Object.fromEntries(Object.keys(vars).map((name) => [name, process.env[name]]));
  Object.assign(process.env, vars);
  for (const [name, value] of Object.entries(vars)) {
    if (value === undefined) {
      delete process.env[name];
    }
  }
  try {
    return run();
  } finally {
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) {
        delete process.env[name];
      } else {
        process.env[name] = value;
      }
    }
  }
};
const bffEnv = (extra = {}) => ({
  NODE_ENV: "production",
  RADA_API_BASE_URL: "https://api.radatrack.example",
  RADA_WEB_ORIGIN: "https://radatrack.example",
  RADA_SESSION_KEY: "a".repeat(64),
  RADA_CLIENT_IP_KEY_ID: undefined,
  RADA_CLIENT_IP_KEY: undefined,
  RADA_CLIENT_IP_SOURCE: undefined,
  ...extra,
});
test("BFF signs the visitor's address for the API with the shared vector", () => {
  const signing = {
    keyId: "test",
    key: createHash("sha256").update("rada-client-ip test vector", "utf8").digest("hex"),
  };
  const at = 1_700_000_000_999;
  assert.deepEqual(
    clientHeaders(
      new Headers({ "x-real-ip": " 41.90.1.2 " }),
      { source: "x-real-ip", signing },
      at,
    ),
    {
      "X-Real-IP": "41.90.1.2",
      "X-Rada-Client-IP": "41.90.1.2",
      "X-Rada-Client-Sig": "v1;k=test;t=1700000000;s=e61Ca0h2eqhxMRaXegDTes2hJpEuR_4kXhHhHZ4i3Os",
    },
  );
  assert.equal(
    clientIpSignature("2001:db8::1", signing, at),
    "v1;k=test;t=1700000000;s=Wjbp53Q3BUhF-jzXDcJ-AwTp7Zut6sCo0v0PmEsh3i4",
  );
  assert.deepEqual(
    clientHeaders(new Headers({ "x-real-ip": "203.0.113.7" }), { source: "x-real-ip" }),
    {
      "X-Real-IP": "203.0.113.7",
    },
  );
  for (const ip of [
    "evil",
    "203.0.113.7, 198.51.100.1",
    "",
    "999.1.1.1",
    "fe80::1%eth0",
    `fe80::1%${"x".repeat(70)}`,
  ]) {
    assert.deepEqual(
      clientHeaders(
        new Headers({ "x-real-ip": ip }),
        { source: "x-real-ip", signing },
        CLIENT_IP_NOW,
      ),
      {},
      ip,
    );
  }
});
test("BFF takes the visitor's address from the configured source only", () => {
  const signing = { keyId: "owner-1", key: CLIENT_IP_KEY };
  const incoming = new Headers({
    "x-real-ip": "198.51.100.9",
    "x-forwarded-for": "10.0.0.1, 192.0.2.44 , 203.0.113.7",
  });
  const forwarded = clientHeaders(
    incoming,
    { source: "x-forwarded-for-last", signing },
    CLIENT_IP_NOW,
  );
  assert.equal(forwarded["X-Rada-Client-IP"], "203.0.113.7");
  assert.equal(forwarded["X-Real-IP"], "203.0.113.7");
  assert.equal(
    clientHeaders(incoming, { source: "x-real-ip", signing }, CLIENT_IP_NOW)["X-Rada-Client-IP"],
    "198.51.100.9",
  );
  assert.deepEqual(
    clientHeaders(
      new Headers({ "x-real-ip": "203.0.113.7", "x-forwarded-for": "203.0.113.7, spoofed" }),
      { source: "x-forwarded-for-last", signing },
      CLIENT_IP_NOW,
    ),
    {},
  );
});
test("BFF client address config is checked at start-up and required in production off loopback", () => {
  assert.throws(() => withEnv(bffEnv(), serverConfig), /required when the API is not on loopback/);
  assert.throws(
    () =>
      withEnv(
        bffEnv({ RADA_CLIENT_IP_KEY_ID: "owner-1", RADA_CLIENT_IP_KEY: CLIENT_IP_KEY }),
        serverConfig,
      ),
    /RADA_CLIENT_IP_SOURCE is required when the API is not on loopback/,
  );
  assert.deepEqual(
    withEnv(bffEnv({ RADA_API_BASE_URL: "http://127.0.0.1:8000" }), serverConfig).clientIp,
    { source: "x-real-ip" },
  );
  assert.deepEqual(
    withEnv(
      bffEnv({
        RADA_CLIENT_IP_KEY_ID: "owner-1",
        RADA_CLIENT_IP_KEY: CLIENT_IP_KEY,
        RADA_CLIENT_IP_SOURCE: "x-forwarded-for-last",
      }),
      serverConfig,
    ).clientIp,
    { source: "x-forwarded-for-last", signing: { keyId: "owner-1", key: CLIENT_IP_KEY } },
  );
  for (const [extra, message] of [
    [{ RADA_CLIENT_IP_KEY_ID: "owner-1" }, /set together/],
    [{ RADA_CLIENT_IP_KEY: CLIENT_IP_KEY }, /set together/],
    [{ RADA_CLIENT_IP_KEY_ID: "Owner_1", RADA_CLIENT_IP_KEY: CLIENT_IP_KEY }, /KEY_ID must match/],
    [
      { RADA_CLIENT_IP_KEY_ID: "owner-1", RADA_CLIENT_IP_KEY: "k".repeat(31) },
      /32 to 256 characters/,
    ],
    [
      { RADA_CLIENT_IP_KEY_ID: "owner-1", RADA_CLIENT_IP_KEY: `${"k".repeat(32)},x` },
      /32 to 256 characters/,
    ],
    [
      { RADA_CLIENT_IP_KEY_ID: "owner-1", RADA_CLIENT_IP_KEY: "k".repeat(257) },
      /32 to 256 characters/,
    ],
    [{ RADA_CLIENT_IP_SOURCE: "x-forwarded-for" }, /RADA_CLIENT_IP_SOURCE must be one of/],
  ]) {
    assert.throws(
      () => withEnv(bffEnv({ RADA_API_BASE_URL: "http://127.0.0.1:8000", ...extra }), serverConfig),
      message,
      JSON.stringify(extra),
    );
  }
});
test("BFF body parsing accepts empty deletes and rejects extra-large JSON", async () => {
  assert.deepEqual(
    await readJsonBody(
      new Request(`${baseUrl}/sessions/one`, {
        method: "DELETE",
      }),
    ),
    {},
  );
  const request = new Request(baseUrl, {
    method: "POST",
    headers: {
      "content-type": "application/json",
    },
    body: JSON.stringify({
      value: "x".repeat(80),
    }),
  });
  await assert.rejects(readJsonBody(request, 20), (error) => error.status === 413);
});
test("BFF body parsing takes a bodiless POST as Next.js streams it and still refuses undeclared bytes", async () => {
  const streamed = (text, headers = {}) =>
    new Request(baseUrl, {
      method: "POST",
      headers,
      body: new ReadableStream({
        start(controller) {
          if (text) {
            controller.enqueue(new TextEncoder().encode(text));
          }
          controller.close();
        },
      }),
      duplex: "half",
    });
  assert.deepEqual(await readJsonBody(streamed("")), {});
  assert.deepEqual(await readJsonBody(streamed("", { "content-length": "0" })), {});
  assert.deepEqual(
    await readJsonBody(streamed('{"a":1}', { "content-type": "application/json; charset=utf-8" })),
    { a: 1 },
  );
  for (const [text, headers] of [
    ['{"a":1}', {}],
    ["a=1", { "content-type": "application/x-www-form-urlencoded" }],
    ["", { "content-type": "text/plain" }],
    ["", { "content-type": "" }],
  ]) {
    await assert.rejects(
      readJsonBody(streamed(text, headers)),
      (error) => error.status === 415 && error.code === "unsupported_media_type",
      JSON.stringify([text, headers]),
    );
  }
});
test("BFF body parsing cancels a client that stalls mid-request", async () => {
  const body = new ReadableStream({
    start() {},
  });
  const request = new Request(baseUrl, {
    method: "POST",
    headers: {
      "content-type": "application/json",
    },
    body,
    duplex: "half",
  });
  await assert.rejects(readJsonBody(request, 100, 10), (error) => error.status === 408);
});

test("the map style origin follows the API's style pattern and fails on anything else", () => {
  assert.equal(DEFAULT_MAP_STYLE_URL, "https://tiles.openfreemap.org/styles/liberty");
  assert.equal(mapStyleOrigin({}), "https://tiles.openfreemap.org");
  assert.equal(mapStyleOrigin({ RADA_MAP_STYLE_URL: "  " }), "https://tiles.openfreemap.org");
  assert.equal(
    mapStyleOrigin({ RADA_MAP_STYLE_URL: "https://maps.rada.example:8443/styles/v1" }),
    "https://maps.rada.example:8443",
  );
  assert.equal(
    mapStyleOrigin({ RADA_MAP_STYLE_URL: "http://127.0.0.1:8080/style.json" }),
    "http://127.0.0.1:8080",
  );
  for (const bad of [
    "http://tiles.openfreemap.org/styles/liberty",
    "https://*.openfreemap.org/styles/liberty",
    "https://tiles.openfreemap.org/styles/liberty?key=abc",
    "https://tiles.openfreemap.org/styles/liberty#x",
    "https://user@tiles.openfreemap.org/styles/liberty",
    "https://Tiles.OpenFreeMap.org/styles",
    "https://tiles.openfreemap.org; script-src *",
    "https://tiles.openfreemap.org 'unsafe-inline'",
    "data:application/json,{}",
    "javascript:alert(1)",
    `https://${"a".repeat(200)}.example`,
  ]) {
    assert.throws(
      () => mapStyleOrigin({ RADA_MAP_STYLE_URL: bad }),
      /Invalid RADA_MAP_STYLE_URL/,
      bad,
    );
  }
});

test("the content security policy adds only the map origin and same-origin workers when a map is drawn", () => {
  const directives = (policy) =>
    Object.fromEntries(policy.split("; ").map((d) => [d.split(" ")[0], d]));
  const plain = directives(contentSecurityPolicy({ nonce: "bm9uY2U=", dev: false }));
  assert.equal(plain["connect-src"], "connect-src 'self'");
  assert.equal(plain["worker-src"], undefined);
  assert.equal(plain["script-src"], "script-src 'self' 'nonce-bm9uY2U=' 'strict-dynamic'");
  assert.equal(plain["style-src"], "style-src 'self' 'nonce-bm9uY2U='");
  assert.equal(plain["base-uri"], "base-uri 'self'");
  assert.equal(plain["object-src"], "object-src 'none'");
  assert.equal(plain["frame-ancestors"], "frame-ancestors 'none'");
  assert.ok("upgrade-insecure-requests" in plain);
  const map = contentSecurityPolicy({
    nonce: "bm9uY2U=",
    dev: false,
    mapOrigin: "https://tiles.openfreemap.org",
  });
  const mapped = directives(map);
  assert.equal(mapped["connect-src"], "connect-src 'self' https://tiles.openfreemap.org");
  assert.equal(mapped["worker-src"], "worker-src 'self'");
  for (const key of Object.keys(plain)) {
    if (key !== "connect-src" && key !== "worker-src") {
      assert.equal(mapped[key], plain[key], key);
    }
  }
  assert.doesNotMatch(map, /\*|unsafe-inline|unsafe-eval/);
  const dev = directives(
    contentSecurityPolicy({ nonce: "n", dev: true, mapOrigin: "http://127.0.0.1:8080" }),
  );
  assert.equal(dev["connect-src"], "connect-src 'self' http://127.0.0.1:8080 ws:");
  assert.equal(dev["upgrade-insecure-requests"], undefined);
});
test("audit details are one plain-text line that keeps markup as text and clips long values", () => {
  const markup = '<img src=x onerror="alert(1)">';
  assert.equal(
    auditDetails({ note: markup, previous_role: null, count: 3 }),
    `note: ${markup}; previous role: none; count: 3`,
  );
  assert.equal(auditDetails({ note: "a".repeat(500) }), `note: ${"a".repeat(119)}…`);
  const many = auditDetails(
    Object.fromEntries(Array.from({ length: 10 }, (_, index) => [`k${index}`, "b".repeat(100)])),
  );
  assert.equal(many.length, 400);
  assert.ok(many.endsWith("…"));
  assert.equal(auditDetails({}), "No details");
  assert.equal(auditActionFilter(" Cash handin. "), "cash_handin.");
  assert.equal(auditActionFilter(markup), null);
});
test("a refused period says how long one may be", () => {
  assert.match(new ApiError(400, "range_invalid").message, /one day to ten years/);
});

test("a page starts at its own earliest entry, or at today while it has none", () => {
  const today = "2026-12-16";
  const firsts = {
    trips_from: "2026-10-17",
    payments_from: null,
    reports_from: "2026-10-12",
  };
  assert.deepEqual(pageBounds(firsts, "trips", today), { first: "2026-10-17", today });
  assert.deepEqual(pageBounds(firsts, "reports", today), { first: "2026-10-12", today });
  assert.deepEqual(pageBounds(firsts, "payments", today), { first: today, today });
  assert.deepEqual(pageBounds(null, "trips", today), { first: null, today });
});

test("a noise choice holds the three states and comes back the same", () => {
  assert.equal(noiseChoice(null), "follow");
  assert.equal(noiseChoice(true), "show");
  assert.equal(noiseChoice(false), "hide");
  for (const shown of [null, true, false]) {
    assert.equal(noiseShown(noiseChoice(shown)), shown);
  }
  assert.equal(shownWord(true), "Shown");
  assert.equal(shownWord(false), "Hidden");
});

test("a noise run reads in plain words, and one still out has no length yet", () => {
  const from = "2026-11-05T10:00:00+03:00";
  assert.equal(
    noiseRunLine({
      kind: "car_wash",
      loops: 0,
      started_at: from,
      ended_at: "2026-11-05T10:40:00+03:00",
    }),
    "Car wash, 40 min",
  );
  assert.equal(
    noiseRunLine({
      kind: "loop",
      loops: 3,
      started_at: from,
      ended_at: "2026-11-05T10:25:00+03:00",
    }),
    "Stage loops: 3, 25 min",
  );
  assert.equal(noiseRunLine({ kind: "fuel", loops: 0, started_at: from, ended_at: null }), "Fuel");
  assert.equal(noiseKindLabel("garage"), "Garage");
  assert.equal(
    noiseRunLine({
      kind: "positioning",
      loops: 1,
      started_at: from,
      ended_at: "2026-11-05T10:12:00+03:00",
    }),
    "Yard move, 12 min",
  );
});

test("the usual trip is the band of the trip's own departure hour in Nairobi, apart from the other bands", () => {
  const band = (start, end, trips, seconds, metres) => ({
    band_start_hour: start,
    band_end_hour: end,
    trips,
    duration_p50_s: seconds,
    distance_p50_m: metres,
  });
  const morning = { band: "05:00–10:00", usual: "42 min, 18.5 km", basis: "from 14 trips" };
  const night = { band: "20:00–05:00", usual: "1 h 30 min, 61.0 km", basis: "from 1 trip" };
  const norms = [band(5, 10, 14, 2520, 18500), band(20, 5, 1, 5400, 61049)];
  assert.deepEqual(usualTripAt([], "2026-11-14T18:07:38+03:00"), { current: null, others: [] });
  assert.deepEqual(usualTripAt(norms, "2026-11-14T06:30:00+03:00"), {
    current: morning,
    others: [night],
  });
  assert.deepEqual(usualTripAt(norms, "2026-11-14T15:07:38Z"), {
    current: null,
    others: [morning, night],
  });
  assert.deepEqual(usualTripAt(norms, "2026-11-14T09:59:59+03:00").current, morning);
  assert.deepEqual(usualTripAt(norms, "2026-11-14T10:00:00+03:00").current, null);
  assert.deepEqual(usualTripAt(norms, "2026-11-14T23:30:00+03:00"), {
    current: night,
    others: [morning],
  });
  assert.deepEqual(usualTripAt(norms, "2026-11-14T01:00:00Z"), {
    current: night,
    others: [morning],
  });
  assert.deepEqual(usualTripAt([band(0, 0, 6, 7200, 900)], "2026-11-14T13:00:00+03:00"), {
    current: { band: "All day", usual: "2 h, 0.9 km", basis: "from 6 trips" },
    others: [],
  });
});

const RULES = {
  version: 4,
  tracker_silent_minutes: 30,
  tracker_parked_minutes: 180,
  tracker_power_lost_volts: 6,
  idle_factor_pct: 200,
  idle_min_minutes: 30,
  idle_min_samples: 10,
  idle_lookback_days: 28,
  idle_day_start: "05:00",
  idle_day_end: "20:00",
  updated_at: "2026-11-24T06:00:00Z",
  updated_by: null,
};

test("an alert-rules change names every threshold over the version read, and the same values change nothing", () => {
  const drafts = alertRuleDrafts(RULES);
  assert.equal(Object.keys(drafts).length, ALERT_RULE_FIELDS.length);
  assert.deepEqual(alertRuleChange(RULES, drafts), {
    body: {
      expected_version: 4,
      tracker_silent_minutes: 30,
      tracker_parked_minutes: 180,
      tracker_power_lost_volts: 6,
      idle_factor_pct: 200,
      idle_min_minutes: 30,
      idle_min_samples: 10,
      idle_lookback_days: 28,
      idle_day_start: "05:00",
      idle_day_end: "20:00",
    },
    changed: false,
    problems: [],
  });
  const change = alertRuleChange(RULES, {
    ...drafts,
    idle_factor_pct: " 250 ",
    idle_day_start: "06:30",
  });
  assert.equal(change.changed, true);
  assert.equal(change.body.idle_factor_pct, 250);
  assert.equal(change.body.idle_day_start, "06:30");
  assert.equal(alertRuleValue(RULES, ALERT_RULE_FIELDS[0]), "30 minutes");
  assert.equal(alertRuleValue(RULES, ALERT_RULE_FIELDS[2]), "6 volts");
  assert.equal(alertRuleValue(RULES, ALERT_RULE_FIELDS[3]), "200 %");
  assert.equal(alertRuleValue(RULES, ALERT_RULE_FIELDS[7]), "05:00");
});

test("an alert-rules change names each slip before saving: whole numbers, ranges, clock times and their order", () => {
  const drafts = alertRuleDrafts(RULES);
  const problems = (changes) => alertRuleChange(RULES, { ...drafts, ...changes }).problems;
  assert.match(problems({ idle_min_samples: "10.5" })[0], /whole number of waits/);
  assert.match(problems({ idle_factor_pct: "-200" })[0], /whole number of %/);
  assert.match(problems({ idle_factor_pct: "99" })[0], /between 100 and 1000 %/);
  assert.match(problems({ tracker_silent_minutes: "5" })[0], /between 10 and 1440 minutes/);
  assert.match(problems({ tracker_power_lost_volts: "21" })[0], /between 1 and 20 volts/);
  assert.match(problems({ idle_day_end: "24:00" })[0], /time of day like 05:00/);
  assert.match(problems({ idle_day_start: "5:00" })[0], /time of day like 05:00/);
  assert.deepEqual(problems({ tracker_silent_minutes: "200" }), [
    "A parked vehicle's tracker gets at least as long as a running one's.",
  ]);
  assert.deepEqual(problems({ idle_day_start: "20:00", idle_day_end: "05:00" }), [
    "The idle alerts start before they stop on the same day.",
  ]);
  assert.equal(alertRuleChange(RULES, { ...drafts, idle_day_end: "" }).body, null);
  assert.match(alertRuleRefusal("rules_stale"), /changed the alert rules while you were editing/);
  assert.match(alertRuleRefusal("rules_invalid"), /Nothing was saved/);
  assert.equal(alertRuleRefusal("step_up_required"), null);
});

test("the own map style drops the OpenStreetMap shop and bus stop layers and keeps the rest", () => {
  const style = ownMapStyle({
    version: 8,
    sprite: "https://tiles.example/sprite",
    layers: [
      { id: "water", type: "fill", "source-layer": "water" },
      { id: "poi_r20", type: "symbol", "source-layer": "poi" },
      { id: "poi_transit", type: "symbol", "source-layer": "poi" },
      { id: "stop", type: "symbol", "source-layer": "transit" },
      { id: "land", type: "background" },
    ],
  });
  assert.deepEqual(
    style.layers.map((layer) => layer.id),
    ["water", "land"],
  );
  assert.equal(style.sprite, "https://tiles.example/sprite");
  assert.throws(() => ownMapStyle({ version: 8 }), /no layers/);
  assert.throws(() => ownMapStyle(null), /no layers/);
});

test("the map style route serves the filtered style and a stale copy when the upstream fails", async () => {
  const real = globalThis.fetch;
  const env = { RADA_MAP_STYLE_URL: "https://maps.rada.example/style" };
  let calls = 0;
  let down = false;
  globalThis.fetch = async () => {
    calls += 1;

    return down
      ? new Response("", { status: 503 })
      : Response.json({
          version: 8,
          layers: [
            { id: "land", type: "background" },
            { id: "poi_r1", type: "symbol", "source-layer": "poi" },
          ],
        });
  };
  try {
    const first = await handleMapStyle(env, 1_000);
    assert.equal(first.status, 200);
    assert.deepEqual(
      (await first.json()).layers.map((layer) => layer.id),
      ["land"],
    );
    await handleMapStyle(env, 2_000);
    assert.equal(calls, 1);
    down = true;
    const stale = await handleMapStyle(env, 1_000 + 7 * 3600_000);
    assert.equal(stale.status, 200);
    assert.equal(calls, 2);
    await handleMapStyle(env, 1_000 + 7 * 3600_000 + 1_000);
    assert.equal(calls, 2);
    const other = await handleMapStyle({ RADA_MAP_STYLE_URL: "https://other.example/style" });
    assert.equal(other.status, 502);
  } finally {
    globalThis.fetch = real;
  }
});

test("stages are one point per published zone and skip impossible coordinates", () => {
  const stages = stageFeatures([
    { id: "a", name: "Odeon", lat: -1.28, lon: 36.82, radius_m: 100, main: true },
    { id: "b", name: "Nowhere", lat: 95, lon: 36.82, radius_m: 100, main: false },
  ]);
  assert.deepEqual(
    stages.features.map((feature) => [feature.properties.name, feature.geometry.coordinates]),
    [["Odeon", [36.82, -1.28]]],
  );
});
