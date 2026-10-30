import { createHmac } from "node:crypto";
import { isIP } from "node:net";

import { ApiError } from "@rada/api-client";

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "[::1]"]);

export const CLIENT_IP_SOURCES = ["x-real-ip", "x-forwarded-for-last"] as const;
export type ClientIpSource = (typeof CLIENT_IP_SOURCES)[number];

export interface ClientIpConfig {
  source: ClientIpSource;
  signing?: { keyId: string; key: string };
}

export function isLoopbackApi(base: string): boolean {
  const url = URL.canParse(base) ? new URL(base) : null;

  return url?.protocol === "http:" && LOOPBACK_HOSTS.has(url.hostname);
}

export function clientAddress(incoming: Headers, source: ClientIpSource): string | undefined {
  const raw =
    source === "x-real-ip"
      ? incoming.get("x-real-ip")
      : incoming.get("x-forwarded-for")?.split(",").at(-1);
  const ip = raw?.trim();

  return ip && ip.length <= 64 && !ip.includes("%") && isIP(ip) ? ip : undefined;
}

export function clientIpSignature(
  ip: string,
  signing: { keyId: string; key: string },
  nowMs: number,
): string {
  const t = Math.floor(nowMs / 1000);
  const mac = createHmac("sha256", signing.key)
    .update(`rada-client-ip/v1\n${signing.keyId}\n${t}\n${ip}`, "utf8")
    .digest("base64url");

  return `v1;k=${signing.keyId};t=${t};s=${mac}`;
}

export function clientHeaders(
  incoming: Headers,
  clientIp: ClientIpConfig = { source: "x-real-ip" },
  nowMs = Date.now(),
): Record<string, string> {
  const ip = clientAddress(incoming, clientIp.source);
  const agent = incoming.get("user-agent");

  return {
    ...(ip ? { "X-Real-IP": ip } : {}),
    ...(ip && clientIp.signing
      ? {
          "X-Rada-Client-IP": ip,
          "X-Rada-Client-Sig": clientIpSignature(ip, clientIp.signing, nowMs),
        }
      : {}),
    ...(agent ? { "User-Agent": agent.slice(0, 200) } : {}),
  };
}

export function requireSameOrigin(request: Request, expectedOrigin: string): void {
  if (
    request.headers.get("origin") !== expectedOrigin ||
    request.headers.get("x-rada-client") !== "web"
  ) {
    throw new ApiError(403, "origin_rejected");
  }
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin") {
    throw new ApiError(403, "origin_rejected");
  }
}

export async function readJsonBody(
  request: Request,
  maximumBytes = 16_384,
  timeoutMs = 10_000,
): Promise<unknown> {
  if (!request.body) {
    return {};
  }
  if (request.headers.get("content-type")?.split(";")[0]?.trim() !== "application/json") {
    throw new ApiError(415, "unsupported_media_type");
  }
  if (Number(request.headers.get("content-length")) > maximumBytes) {
    throw new ApiError(413, "payload_too_large");
  }
  const reader = request.body.getReader();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    void reader.cancel().catch(() => undefined);
  }, timeoutMs);
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    for (;;) {
      const part = await reader.read();
      if (part.done) {
        break;
      }
      size += part.value.byteLength;
      if (size > maximumBytes) {
        await reader.cancel();
        throw new ApiError(413, "payload_too_large");
      }
      chunks.push(part.value);
    }
  } finally {
    clearTimeout(timer);
    reader.releaseLock();
  }
  if (timedOut) {
    throw new ApiError(408, "request_timeout");
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const part of chunks) {
    bytes.set(part, offset);
    offset += part.length;
  }
  try {
    return JSON.parse(new TextDecoder().decode(bytes)) as unknown;
  } catch {
    throw new ApiError(400, "invalid");
  }
}
