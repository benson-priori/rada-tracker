import { ApiError } from "@rada/api-client";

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
