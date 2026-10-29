import assert from "node:assert/strict";
import test from "node:test";
import { pathToFileURL } from "node:url";
const load = (name) => import(pathToFileURL(`${process.env.RADA_CORE_BUILD}/${name}.mjs`).href);
const { ApiClient, ApiError } = await load("client");
const { SessionManager } = await load("session");
const { formatMoney, parseMoney } = await load("format");
const { imageMime, MAX_IMAGE_BYTES } = await load("images");
const { requireSameOrigin, readJsonBody } = await load("guards");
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
  for (const headers of [
    {
      origin: "https://evil.example",
      "x-rada-client": "web",
    },
    {
      origin,
    },
    {
      origin,
      "x-rada-client": "web",
      "sec-fetch-site": "cross-site",
    },
  ]) {
    assert.throws(
      () => requireSameOrigin(request(headers), origin),
      (error) => error.status === 403,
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
