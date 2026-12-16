import { type FieldError, parseErrorEnvelope } from "@rada/contracts/errors";

import type { ApiQuery, ApiRequest, ApiTransport, Decoder } from "./contracts";
import { recordServerTime, waitText } from "./server-clock";

export { OTP_RESEND_COOLDOWN_SECONDS, resendSecondsRemaining, waitText } from "./server-clock";

export const MAX_CSV_BYTES = 8_388_608;

/**
 * Waits before each repeat of a read that failed in transit. A GET changes nothing, so a phone on a weak signal tries
 * again instead of showing an error for a dropped packet or a gateway that was restarting. A refusal (4xx, 429
 * included) and a server fault (500) are answers, never repeated; a write is never repeated either, because its
 * outcome is unknown once it has left the phone.
 */
export const READ_RETRY_DELAYS_MS: readonly number[] = [400, 1_200];
const RETRIED_STATUSES = new Set([502, 503, 504]);

export type FailureOutcome = "rejected" | "unavailable" | "unknown" | "invalid_response";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly requestId: string | null = null,
    readonly outcome: FailureOutcome = "rejected",
    readonly retryAfter: number | null = null,
    readonly fields: readonly FieldError[] = [],
  ) {
    super(errorMessage(status, code, outcome, retryAfter));
    this.name = "ApiError";
  }

  /** The rule the API says `path` (such as `body.text`) breaks, or null when it named no rule there. */
  fieldRule(path: string): string | null {
    return this.fields.find((field) => field.path === path)?.type ?? null;
  }

  /**
   * The support reference to show the person, or null when there is nothing for support to look up.
   * A 4xx means the server understood the request and refused it on its merits, so a wrong PIN, a wrong
   * code or a rejected field shows none: a reference there dresses the person's own mistake up as a fault
   * in Rada. Only a server that broke, or an answer Rada could not read, is Rada's to explain. `requestId`
   * stays whole either way, because telemetry wants every failure correlated.
   */
  get reference(): string | null {
    return this.status >= 500 || this.outcome === "invalid_response" ? this.requestId : null;
  }
}

export interface ApiClientOptions {
  baseUrl: string;
  credentials?: RequestCredentials;
  timeoutMs?: number;
  allowInsecureLocalhost?: boolean;
  fetchImpl?: typeof fetch;
  getHeaders?: () => Promise<Readonly<Record<string, string>>>;
  onResponse?: (metadata: { status: number; requestId: string | null }) => void;
}

export class ApiClient implements ApiTransport {
  private readonly fetchImpl: typeof fetch;
  private readonly timeoutMs: number;
  constructor(private readonly options: ApiClientOptions) {
    validateBaseUrl(options.baseUrl, options.allowInsecureLocalhost ?? false);
    // A browser's fetch throws "Illegal invocation" when called as a method of another object.
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.timeoutMs = options.timeoutMs ?? 15_000;
    if (this.timeoutMs < 1 || this.timeoutMs > 120_000) {
      throw new Error("Invalid HTTP deadline");
    }
  }
  async request<T>(path: string, decoder: Decoder<T>, request: ApiRequest = {}): Promise<T> {
    const method = request.method ?? "GET";
    for (let attempt = 0; ; attempt += 1) {
      try {
        return await this.send(path, decoder, request, method);
      } catch (error) {
        const delay = method === "GET" ? retryDelay(error, attempt) : null;
        if (delay === null || request.signal?.aborted) {
          throw error;
        }
        await pause(delay, request.signal);
        if (request.signal?.aborted) {
          throw cancelled();
        }
      }
    }
  }

  private async send<T>(
    path: string,
    decoder: Decoder<T>,
    request: ApiRequest,
    method: NonNullable<ApiRequest["method"]>,
  ): Promise<T> {
    const controller = new AbortController();
    let timedOut = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const cancel = () => controller.abort();
    request.signal?.addEventListener("abort", cancel, {
      once: true,
    });
    if (request.signal?.aborted) {
      controller.abort();
    }
    try {
      // The deadline covers the exchange with Rada, not the headers: renewing an expired session is a request of its
      // own with its own deadline, and counting it here left a slow renewal only seconds for the call it served.
      const headers = new Headers(await this.options.getHeaders?.());
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, this.timeoutMs);
      headers.set("Accept", request.responseType === "csv" ? "text/csv" : "application/json");
      for (const [name, value] of Object.entries(request.headers ?? {})) {
        headers.set(name, value);
      }
      let body: BodyInit | undefined;
      if (request.body !== undefined) {
        if (typeof FormData !== "undefined" && request.body instanceof FormData) {
          body = request.body;
        } else {
          headers.set("Content-Type", "application/json");
          body = JSON.stringify(request.body);
        }
      }
      const response = await this.fetchImpl(buildUrl(this.options.baseUrl, path, request.query), {
        method,
        headers,
        signal: controller.signal,
        ...(body !== undefined
          ? {
              body,
            }
          : {}),
        credentials: this.options.credentials ?? "omit",
        cache: "no-store",
        redirect: "error",
      });
      const requestId = safeReference(response.headers.get("x-request-id"));
      recordServerTime(response.headers.get("x-rada-server-time") ?? response.headers.get("date"));
      try {
        this.options.onResponse?.({
          status: response.status,
          requestId,
        });
      } catch {
        console.error(
          JSON.stringify({
            event: "telemetry.callback_failed",
          }),
        );
      }
      if (response.status === 204) {
        if (!response.ok) {
          throw new ApiError(response.status, "http_error", requestId);
        }

        return decode(decoder, undefined, requestId);
      }
      let payload: unknown;
      try {
        payload = await readPayload(
          response,
          requestId,
          response.ok ? request.responseType : "json",
        );
      } catch (caught) {
        if (response.ok || !(caught instanceof ApiError) || caught.code === "response_too_large") {
          throw caught;
        }
        // A refusal whose body is not Rada's JSON, such as the proxy's page while the API restarts, is still that
        // status: a 502 from the gateway is an outage to wait out, not an answer Rada could not read.
        payload = undefined;
      }
      if (!response.ok) {
        const error = parseErrorEnvelope(payload)?.error;
        const retry = Number(response.headers.get("retry-after"));
        throw new ApiError(
          response.status,
          error?.code ?? "http_error",
          error?.request_id ?? requestId,
          method !== "GET" && response.status >= 500 ? "unknown" : "rejected",
          Number.isInteger(retry) && retry > 0 && retry <= 3600 ? retry : null,
          error?.fields ?? [],
        );
      }

      return decode(decoder, payload, requestId);
    } catch (error) {
      if (error instanceof ApiError) {
        if (method !== "GET" && error.outcome === "invalid_response") {
          throw new ApiError(
            error.status,
            error.code,
            error.requestId,
            "unknown",
            error.retryAfter,
          );
        }
        throw error;
      }
      if (request.signal?.aborted) {
        throw cancelled();
      }
      throw new ApiError(
        timedOut ? 504 : 503,
        timedOut ? "request_timeout" : "network_unavailable",
        null,
        method === "GET" ? "unavailable" : "unknown",
      );
    } finally {
      clearTimeout(timer);
      controller.abort();
      request.signal?.removeEventListener("abort", cancel);
    }
  }
}

/** How long to wait before repeating a read after `error` on attempt `attempt` (0 for the first), or null to stop.
 *  A deadline that ran out is repeated once only, so a dead link costs two deadlines, not three. */
export function retryDelay(error: unknown, attempt: number): number | null {
  if (!(error instanceof ApiError) || attempt >= READ_RETRY_DELAYS_MS.length) {
    return null;
  }
  if (error.code === "request_timeout") {
    return attempt === 0 ? (READ_RETRY_DELAYS_MS[0] ?? null) : null;
  }
  const transit =
    error.code === "network_unavailable" ||
    (RETRIED_STATUSES.has(error.status) && error.outcome !== "invalid_response");
  if (!transit || (error.retryAfter !== null && error.retryAfter > 2)) {
    return null;
  }

  return READ_RETRY_DELAYS_MS[attempt] ?? null;
}

function cancelled(): Error {
  return Object.assign(new Error("Request cancelled"), {
    name: "AbortError",
  });
}

function pause(ms: number, signal: AbortSignal | undefined): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal?.addEventListener("abort", done, { once: true });
  });
}

function decode<T>(decoder: Decoder<T>, payload: unknown, requestId: string | null): T {
  try {
    return decoder.parse(payload);
  } catch {
    throw new ApiError(502, "invalid_response", requestId, "invalid_response");
  }
}

async function readPayload(
  response: Response,
  requestId: string | null,
  responseType: "json" | "csv" = "json",
): Promise<unknown> {
  const limit = responseType === "csv" ? MAX_CSV_BYTES : 2_097_152;
  if (Number(response.headers.get("content-length")) > limit) {
    throw new ApiError(502, "response_too_large", requestId, "invalid_response");
  }
  const contentType = response.headers.get("content-type") ?? "";
  const mediaType = contentType.split(";")[0]?.trim().toLowerCase();
  if (responseType === "csv" ? mediaType !== "text/csv" : !mediaType?.includes("json")) {
    throw new ApiError(502, "invalid_response", requestId, "invalid_response");
  }
  const charset = /(?:^|;)\s*charset\s*=\s*"?([^";\s]+)/i.exec(contentType)?.[1];
  if (responseType === "csv" && charset && !/^utf-?8$/i.test(charset)) {
    throw new ApiError(502, "invalid_response", requestId, "invalid_response");
  }
  let text: string;
  if (response.body?.getReader && typeof TextDecoder !== "undefined") {
    const reader = response.body.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        size += value.byteLength;
        if (size > limit) {
          await reader.cancel();
          throw new ApiError(502, "response_too_large", requestId, "invalid_response");
        }
        chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.length;
    }
    try {
      text = new TextDecoder("utf-8", {
        fatal: true,
        ignoreBOM: responseType === "csv",
      }).decode(bytes);
    } catch {
      throw new ApiError(502, "invalid_response", requestId, "invalid_response");
    }
  } else {
    if (responseType === "csv") {
      throw new ApiError(502, "invalid_response", requestId, "invalid_response");
    }
    text = await response.text();
    if (text.length > limit) {
      throw new ApiError(502, "response_too_large", requestId, "invalid_response");
    }
  }
  if (responseType === "csv") {
    if (!text.length) {
      throw new ApiError(502, "invalid_response", requestId, "invalid_response");
    }

    return text;
  }
  try {
    return JSON.parse(text) as unknown;
  } catch {
    throw new ApiError(502, "invalid_response", requestId, "invalid_response");
  }
}

export function validateBaseUrl(base: string, allowLocal = false): void {
  if (/^\/(?:[a-zA-Z0-9_-]+\/?)*$/.test(base) && !base.startsWith("//")) {
    return;
  }
  let url: URL;
  try {
    url = new URL(base);
  } catch {
    throw new Error("Invalid API base URL");
  }
  const local = allowLocal && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    (url.protocol !== "https:" && !(local && url.protocol === "http:"))
  ) {
    throw new Error("API base URL requires HTTPS without credentials, query or fragment");
  }
}

function buildUrl(base: string, path: string, query?: ApiQuery): string {
  if (!path.startsWith("/") || path.startsWith("//") || /[?#\\]/.test(path)) {
    throw new Error("Invalid API path");
  }
  const segments = path.slice(1).split("/");
  for (const segment of segments) {
    const decoded = decodeURIComponent(segment);
    if (
      !decoded ||
      decoded === "." ||
      decoded === ".." ||
      /[%/\\]/.test(decoded) ||
      Array.from(decoded).some((char) => char.charCodeAt(0) < 32)
    ) {
      throw new Error("Invalid API segment");
    }
  }
  const root = base.replace(/\/+$/, "");
  const target = `${root}/${segments.join("/")}`;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== null && value !== undefined) {
      params.set(key, String(value));
    }
  }

  return params.size ? `${target}?${params.toString()}` : target;
}

function safeReference(value: string | null): string | null {
  return value && /^[a-zA-Z0-9_-]{1,80}$/.test(value) ? value : null;
}

const UNREACHED: Readonly<Record<string, string>> = {
  network_unavailable: "Rada could not be reached. Check your internet connection",
  request_timeout: "Rada took too long to answer. Check your internet connection",
};
const SESSION_ENDED = new Set(["unauthenticated", "invalid_refresh", "http_error"]);
const NO_PERMISSION = new Set([
  "permission_denied",
  "forbidden",
  "tenant_forbidden",
  "not_staff",
  "not_a_member",
  "http_error",
]);

/**
 * What the person reads. A refusal that has its own sentence below says exactly what Rada refused. One that has none
 * ends at the sentence for its status, which says only what that status proves: it never guesses at a cause, because
 * a wrong password that read as an expired session sent people looking for the wrong problem.
 */
function errorMessage(
  status: number,
  code: string,
  outcome: FailureOutcome,
  retryAfter: number | null,
): string {
  if (code === "response_too_large") {
    return "This export is too large. Choose a shorter date range and try again.";
  }
  if (code === "email_unavailable") {
    return "We could not send the email. The problem is on our side, not with your details. Try again in a few minutes. If it keeps failing, contact Rada support.";
  }
  if (code === "evidence_cleanup_failed") {
    return "This phone could not delete its copy of the photo. Reload the job to see whether the photo was sent.";
  }
  if (code === "demo_operation_unavailable") {
    return "This can't be done with sample data.";
  }
  const unreached = UNREACHED[code];
  if (unreached) {
    return outcome === "unknown"
      ? `${unreached}, then reload to see whether this went through before trying again.`
      : `${unreached} and try again.`;
  }
  if (outcome === "unknown") {
    return "The result could not be confirmed. Reload the latest state before trying again.";
  }
  if (outcome === "invalid_response") {
    return "Rada sent an answer this app could not read. Try again. If it still fails, ask Rada support.";
  }
  if (code === "invalid_credentials") {
    return "That email or password is not right. Check both and try again.";
  }
  if (code === "sign_in_expired") {
    return "That code has expired. Start again to get a new one.";
  }
  if (code === "sign_in_closed") {
    return "Too many wrong codes, so this sign-in was closed. Start again to get a new code.";
  }
  if (code === "session_changed") {
    return "Your sign-in changed while this was loading. Try again.";
  }
  if (code === "session_storage_failed") {
    return "This phone could not save your sign-in. Sign in again.";
  }
  if (code === "logout_pending") {
    return "Signing out has not finished. Check your internet connection and try again.";
  }
  if (code === "origin_rejected") {
    return "Rada could not confirm that this came from its own page. Reload the page and try again.";
  }
  if (code === "actor_disabled") {
    return "This account is disabled. Ask whoever runs your Rada account, or Rada support.";
  }
  if (code === "payload_too_large") {
    return "That is too large to send.";
  }
  if (code === "budget_exhausted") {
    return "This account has used today's allowance of requests to Rada. It renews at the start of the next operating day.";
  }
  if (code === "feature_off") {
    return "Your current service package does not include this feature.";
  }
  if (code === "step_up_required") {
    return "Verify your identity to continue.";
  }
  if (code === "cooling_period") {
    return "This change is temporarily restricted after a security change.";
  }
  if (code === "camera_permission_required") {
    return "Allow camera access to capture installation evidence.";
  }
  if (code === "location_permission_required") {
    return "Allow Rada to use this phone's location, then try again.";
  }
  if (code === "location_unavailable") {
    return "This phone could not find where it is. Move into the open and try again.";
  }
  if (code === "zone_name_taken") {
    return "Another place already has that name. Choose a different one.";
  }
  if (code === "zone_names_changed") {
    return "Someone changed this place's names while you were here. Check the names, then try again.";
  }
  if (code === "name_invalid" || code === "aliases_invalid") {
    return "Use a name of up to 60 characters, without a phone number in it.";
  }
  if (code === "invalid_image") {
    return "Use a JPEG or PNG photograph under 5 MB.";
  }
  if (code === "image_too_detailed") {
    return "Set the camera to 25 megapixels or less and take the photo again.";
  }
  if (code === "payment_time_outside_trip") {
    return "The vehicle was not on that trip when this payment was made. Choose another trip.";
  }
  if (code === "payment_state") {
    return "This payment is no longer unmatched. Reload the list to see where it went.";
  }
  if (code === "payment_not_found") {
    return "This payment could not be found. Reload the list.";
  }
  if (code === "trip_not_found") {
    return "That trip could not be found. Choose another trip.";
  }
  if (code === "phone_invalid") {
    return "Enter a Kenyan mobile number, like 0712 345 678.";
  }
  if (code === "phone_in_use") {
    return "That phone number is already registered to a Rada account.";
  }
  if (code === "email_in_use") {
    return "That email address is already registered to a Rada account.";
  }
  if (code === "email_invalid") {
    return "Enter a valid email address.";
  }
  if (code === "email_missing") {
    return "This account has no email address on file. Ask Rada support to add one.";
  }
  if (code === "email_undeliverable") {
    return "Our email service does not accept that email address. Check it for mistakes, or ask Rada support.";
  }
  if (code === "link_invalid") {
    return "This link has expired or was already used. Ask your administrator for a new one.";
  }
  if (code === "password_set") {
    return "This person already has a password.";
  }
  if (code === "password_too_short") {
    return "Use at least 12 characters.";
  }
  if (code === "password_too_long") {
    return "Use at most 128 characters.";
  }
  if (code === "password_contains_email") {
    return "Leave your email name out of the password.";
  }
  if (code === "password_breached") {
    return "This password appears in a known data leak. Choose another.";
  }
  if (code === "password_not_checkable") {
    return "Choose a different password.";
  }
  if (code === "breach_check_unavailable") {
    return "We could not check your password just now. Try again shortly.";
  }
  if (code === "office_app_url_unset") {
    return "Password links are not set up on this server yet.";
  }
  if (code === "too_many_attempts") {
    return retryAfter
      ? `Too many wrong tries. Try again in ${waitText(retryAfter)}.`
      : "Too many wrong tries. Wait a while, then try again.";
  }
  if (code === "user_unknown") {
    return "That account could not be found, or it is no longer active.";
  }
  if (code === "last_super") {
    return "This is the last active super admin, and without one nobody can manage staff. Make another staff member a super admin first.";
  }
  if (code === "self_disable") {
    return "You can't disable your own account. Ask another super admin to do it.";
  }
  if (code === "invalid_code") {
    return "That code is not right or has expired. Check it and try again.";
  }
  if (code === "role_held") {
    return "This account already has that access.";
  }
  if (code === "app_access_missing" || code === "wrong_app") {
    return "This account does not have access to this app. Ask whoever runs your Rada account, or Rada support, to add it.";
  }
  if (code === "staff_account") {
    return "This email belongs to a Rada staff account. Staff sign in on the Rada office site, not here.";
  }
  if (code === "imei_invalid" || code === "imei_check_digit") {
    return "That IMEI is not valid. Check the 15 digits on the tracker's label.";
  }
  if (code === "iccid_invalid") {
    return "That SIM number is not valid. Enter the 18 to 22 digits printed on the SIM.";
  }
  if (code === "iccid_in_use") {
    return "That SIM is already recorded on another tracker.";
  }
  if (code === "attestation_changed") {
    return "The tracker reported another SIM while you were deciding. Check the SIM it reports now and choose again.";
  }
  if (code === "model_unknown") {
    return "Rada has no device profile for that model. Check the model name.";
  }
  if (code === "plate_invalid") {
    return "That plate is not valid. Enter it like KDM 295M.";
  }
  if (code === "device_not_in_stock") {
    return "This tracker is no longer in stock: it is in a fleet or fitted, so it can't be changed here. Reload it.";
  }
  if (code === "tenant_not_found") {
    return "That fleet was not found. Search for it again.";
  }
  if (code === "tenant_inactive") {
    return "That fleet is suspended or closed.";
  }
  if (code === "vehicle_not_found") {
    return "That vehicle could not be found. Reload the list.";
  }
  if (code === "same_tenant") {
    return "The vehicle is already in that fleet. Choose another fleet.";
  }
  if (code === "reason_invalid") {
    return "Say why this vehicle is moving, in up to 200 characters.";
  }
  if (code === "trip_live") {
    return "This vehicle is on a trip right now. Close the trip first, then move it.";
  }
  if (code === "member_unknown") {
    return "One of the people you chose is no longer on this account. Reload the list and choose again.";
  }
  if (code === "users_required") {
    return "Choose who this vehicle belongs to, or untick everyone to leave it to nobody.";
  }
  if (code === "device_unknown") {
    return "That tracker is not in the inventory. Reload the list.";
  }
  if (code === "phone_unknown") {
    return "That phone is not one of this technician's. Reload the list.";
  }
  if (code === "phone_not_pending") {
    return "That phone is locked, so it can't be approved. Ask the technician to register it again.";
  }
  if (code === "phone_pending") {
    return "This phone is still waiting for approval from the Rada office. Once they approve it, request a new code and sign in.";
  }
  if (code === "phone_locked") {
    return "This phone can no longer sign in: the Rada office declined it, another phone was approved for your account, or it was locked. Request a new code to register this phone again. The office may need to approve it.";
  }
  if (code === "invalid_device" || code === "device_mismatch") {
    return "Rada did not recognise this phone. Request a new code to register it again.";
  }
  if (code === "plate_in_use") {
    return "That plate is already registered in Rada. Check it, or ask Rada support.";
  }
  if (code === "device_not_found") {
    return "That tracker is not in your fleet's inventory. Check the 15-digit IMEI on its label.";
  }
  if (code === "device_in_use") {
    return "That tracker is on another vehicle. Unlink it there first.";
  }
  if (code === "main_zone_required") {
    return "Mark at least one zone as a terminus.";
  }
  if (code === "zone_set_empty") {
    return "Add at least one zone before publishing.";
  }
  if (code === "zone_set_too_large") {
    return "A fleet can have up to 200 zones. Delete one before adding another.";
  }
  if (code === "zone_set_published") {
    return "That version is already published. Reload to edit the current draft.";
  }
  if (code === "draft_changed") {
    return "The draft changed since it was shown. The latest is on screen now; review it and publish again.";
  }
  if (code === "zone_invalid") {
    return "That zone is not valid. Check its name, position and radius.";
  }
  if (code === "stale_version") {
    return "Someone changed this wording since you opened it. The latest text is on screen now; review it and save again.";
  }
  if (code === "guarded_writes_off") {
    return "Guarded wordings can't be changed yet. They stay as approved until Rada's security notice to staff is switched on.";
  }
  if (code === "staff_untrusted") {
    return "A staff account can't change a guarded wording in its first 72 hours after it is created or reset.";
  }
  if (code === "wording_not_found") {
    return "Rada has no SMS wording with that name. Reload the list.";
  }
  if (code === "audit_filter_invalid") {
    return "Filter by an action's name, like identity.phone_changed, or by the start of one ending in a dot, like device.";
  }
  if (code === "invite_not_found") {
    return "This invitation can't be used. It may have expired, been used already, or been sent to another number. Ask the fleet owner to send a new one.";
  }
  if (code === "range_invalid") {
    return "Choose a period of one day to ten years. A report can't end after today's operating day.";
  }
  if (status === 401) {
    return SESSION_ENDED.has(code)
      ? "You are no longer signed in. Sign in again."
      : "Rada did not accept that sign-in. Try again, or ask Rada support.";
  }
  if (status === 403) {
    return NO_PERMISSION.has(code)
      ? "You do not have permission to do that."
      : "Rada does not allow this. If you think it should, ask Rada support.";
  }
  if (status === 404) {
    return "That item could not be found.";
  }
  if (status === 409) {
    return /(?:_state|_stale|_changed|^version_conflict)$/.test(code)
      ? "This item changed. Reload it before saving again."
      : "This clashes with what Rada already has on record. Reload to see the latest before trying again.";
  }
  if (status === 429) {
    return retryAfter
      ? `Too many requests in a short time. Try again in ${waitText(retryAfter)}.`
      : "Too many requests in a short time. Wait a moment, then try again.";
  }
  if (status === 500) {
    return "Something went wrong inside Rada. It was not something you did. Try again shortly.";
  }
  if (status > 500) {
    return "Rada is temporarily unavailable. Try again shortly.";
  }

  return /(?:^|_)invalid$/.test(code)
    ? "Check your entries and try again."
    : "Rada could not accept this. Reload and try again. If it still fails, ask Rada support.";
}
