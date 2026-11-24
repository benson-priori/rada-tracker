import assert from "node:assert/strict";
import test from "node:test";
import { pathToFileURL } from "node:url";

const { ApiClient, ApiError, MAX_CSV_BYTES } = await import(
  pathToFileURL(`${process.env.RADA_CORE_BUILD}/client.mjs`).href
);
const csv = '\ufeffDay,Plate,From,Taken (KSh)\r\n2026-10-29,KDA 001A,"Ngũgĩ, East",\r\n';
const decoder = {
  parse(value) {
    assert.equal(typeof value, "string");

    return value;
  },
};
const headers = { "content-type": "text/csv; charset=utf-8", "x-request-id": "export-test" };
const create = (fetchImpl, options = {}) =>
  new ApiClient({ baseUrl: "https://api.example.invalid", fetchImpl, ...options });
const download = (client, request = {}) =>
  client.request("/reports/trips.csv", decoder, { responseType: "csv", ...request });

test("CSV reads preserve BOM, UTF-8, CRLF, quoted cells and hidden-money blanks", async () => {
  const client = create(async (_url, init) => {
    assert.equal(init.headers.get("accept"), "text/csv");
    assert.equal(init.redirect, "error");
    assert.equal(init.cache, "no-store");

    return new Response(csv, { headers });
  });
  assert.equal(await download(client), csv);
});

test("CSV reads preserve the server's escaped formula cells", async () => {
  const protectedCsv = '\ufeffPlate,From\r\nKDA 001A,"\'=1+1"\r\n';
  assert.equal(
    await download(create(async () => new Response(protectedCsv, { headers }))),
    protectedCsv,
  );
});

test("CSV requests still decode refused JSON envelopes and Retry-After", async () => {
  const client = create(
    async () =>
      new Response(
        JSON.stringify({
          error: { code: "rate_limited", status: 429, request_id: "export-limit" },
        }),
        {
          status: 429,
          headers: { "content-type": "application/json", "retry-after": "20" },
        },
      ),
  );
  await assert.rejects(download(client), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 429);
    assert.equal(error.requestId, "export-limit");
    assert.equal(error.retryAfter, 20);

    return true;
  });
});

for (const type of [
  "text/html",
  "application/json",
  "text/csvish",
  "text/csv; charset=iso-8859-1",
]) {
  test(`a successful ${type} response cannot become a CSV download`, async () => {
    const client = create(async () => new Response(csv, { headers: { "content-type": type } }));
    await assert.rejects(
      download(client),
      (error) => error instanceof ApiError && error.code === "invalid_response",
    );
  });
}

test("declared oversized CSV responses are refused before the body is consumed", async () => {
  let pulled = 0;
  let aborted = false;
  const client = create(async (_url, init) => {
    init.signal.addEventListener("abort", () => {
      aborted = true;
    });

    return new Response(
      new ReadableStream({
        pull() {
          pulled += 1;
        },
      }),
      {
        headers: { ...headers, "content-length": String(MAX_CSV_BYTES + 1) },
      },
    );
  });
  await assert.rejects(
    download(client),
    (error) => error instanceof ApiError && error.code === "response_too_large",
  );
  assert.equal(aborted, true);
  assert.ok(pulled <= 1);
});

test("streamed CSV responses cannot evade the byte cap by omitting Content-Length", async () => {
  let cancelled = false;
  let sent = false;
  const body = new ReadableStream({
    pull(controller) {
      if (!sent) {
        sent = true;
        controller.enqueue(new Uint8Array(MAX_CSV_BYTES));
      } else {
        controller.enqueue(new Uint8Array([65]));
      }
    },
    cancel() {
      cancelled = true;
    },
  });
  await assert.rejects(
    download(create(async () => new Response(body, { headers }))),
    (error) => error instanceof ApiError && error.code === "response_too_large",
  );
  assert.equal(cancelled, true);
});

test("UTF-8 codepoints and BOM split across response chunks stay intact", async () => {
  const bytes = new TextEncoder().encode(csv);
  const body = new ReadableStream({
    start(controller) {
      for (const byte of bytes) {
        controller.enqueue(new Uint8Array([byte]));
      }
      controller.close();
    },
  });
  assert.equal(await download(create(async () => new Response(body, { headers }))), csv);
});

for (const body of [new Uint8Array([0xff, 0xfe]), ""]) {
  test(`invalid or empty CSV bodies do not produce a file (${typeof body})`, async () => {
    await assert.rejects(
      download(create(async () => new Response(body, { headers }))),
      (error) => error instanceof ApiError && error.code === "invalid_response",
    );
  });
}

test("a response interrupted after its first chunk returns no partial file", async () => {
  let reads = 0;
  const body = new ReadableStream({
    pull(controller) {
      if (reads++ === 0) {
        controller.enqueue(new TextEncoder().encode("Day,Plate\r\n"));
      } else {
        controller.error(new Error("connection interrupted"));
      }
    },
  });
  await assert.rejects(
    download(create(async () => new Response(body, { headers }))),
    (error) => error instanceof ApiError && error.outcome === "unavailable",
  );
});

function stalledStream(signal) {
  return new ReadableStream({
    start(controller) {
      signal.addEventListener(
        "abort",
        () => controller.error(new DOMException("Aborted", "AbortError")),
        { once: true },
      );
    },
  });
}

test("cancelling a CSV read while its body is pending returns AbortError", async () => {
  const controller = new AbortController();
  let start;
  const started = new Promise((resolve) => {
    start = resolve;
  });
  const client = create(async (_url, init) => {
    const response = new Response(stalledStream(init.signal), { headers });
    start();

    return response;
  });
  const result = download(client, { signal: controller.signal });
  await started;
  controller.abort();
  await assert.rejects(result, (error) => error.name === "AbortError");
});

test("the deadline covers CSV body consumption after headers arrive", async () => {
  const client = create(
    async (_url, init) => new Response(stalledStream(init.signal), { headers }),
    { timeoutMs: 10 },
  );
  await assert.rejects(
    download(client),
    (error) => error instanceof ApiError && error.status === 504 && error.outcome === "unavailable",
  );
});
