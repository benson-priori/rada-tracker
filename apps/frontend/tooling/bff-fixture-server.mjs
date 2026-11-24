// Loopback-only synthetic upstream for tests of the actual Next.js BFF handlers.
import { randomBytes, randomUUID } from "node:crypto";
import fs from "node:fs";
import { createServer } from "node:http";

const { csv } = JSON.parse(
  fs.readFileSync(new URL("../tests/fixtures/trip-export.json", import.meta.url)),
);
const fixtures = JSON.parse(
  fs.readFileSync(new URL("../packages/demo-data/src/fixtures.json", import.meta.url)),
);
const pair = {
  access_token: `rada_at_${randomBytes(32).toString("base64url")}`,
  refresh_token: `rada_rt_${randomBytes(32).toString("base64url")}`,
  expires_in: 900,
  session_id: randomUUID(),
  kind: "web",
  token_type: "Bearer",
  new_device: false,
};
let pending = 0;

function json(response, status, body) {
  response.writeHead(status, { "content-type": "application/json" });
  response.end(JSON.stringify(body));
}

function refused(response, status, code) {
  json(response, status, { error: { code, status, request_id: "fixture-export-reference" } });
}

const server = createServer((request, response) => {
  const url = new URL(request.url, "http://127.0.0.1:18000");
  if (url.pathname === "/health") {
    json(response, 200, { ready: true });

    return;
  }
  if (url.pathname === "/test/export-state") {
    json(response, 200, { pending });

    return;
  }
  if (url.pathname === "/auth/otp/verify" && request.method === "POST") {
    json(response, 200, pair);

    return;
  }
  if (request.headers.authorization !== `Bearer ${pair.access_token}`) {
    refused(response, 401, "unauthenticated");

    return;
  }
  if (url.pathname === "/sessions" && request.method === "GET") {
    json(response, 200, { items: fixtures.data.sessions });

    return;
  }
  if (url.pathname.startsWith("/sessions/") && request.method === "DELETE") {
    if (
      fixtures.data.sessions.some(
        (row) => !row.current && url.pathname === `/sessions/${row.session_id}`,
      )
    ) {
      response.writeHead(204);
      response.end();
    } else {
      refused(response, 404, "not_found");
    }

    return;
  }
  if (url.pathname !== "/reports/trips.csv" || request.method !== "GET") {
    refused(response, 404, "not_found");

    return;
  }
  if (request.headers["x-rada-tenant"] !== fixtures.actors.owner.tenant_id) {
    refused(response, 403, "permission_denied");

    return;
  }
  const day = url.searchParams.get("to");
  if (day === "2026-10-28") {
    refused(response, 403, "permission_denied");

    return;
  }
  if (day === "2026-10-27") {
    response.writeHead(200, { "content-type": "text/html" });
    response.end("<script>untrusted response</script>");

    return;
  }
  if (day === "2026-10-26") {
    response.writeHead(200, { "content-type": "text/csv", "content-length": 8_388_609 });
    response.end("oversized");

    return;
  }
  response.writeHead(200, {
    "content-type": "text/csv; charset=utf-8",
    "content-disposition": 'attachment; filename="untrusted-upstream.html"',
  });
  if (day === "2026-10-24") {
    pending += 1;
    response.on("close", () => {
      pending -= 1;
    });
    response.write("Day,Plate\r\n");

    return;
  }
  response.end(csv);
});
server.listen(18000, "127.0.0.1");
