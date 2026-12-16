export const OTP_RESEND_COOLDOWN_SECONDS = 60;

let perfToServerOffsetMs: number | null = null;

function monotonicNowMs(): number {
  return typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();
}

/** Records the server's clock from an HTTP `Date` or `X-Rada-Server-Time` header, anchored to the monotonic clock
 *  so client wall-clock changes or skew do not affect OTP resend countdowns. */
export function recordServerTime(header: string | null | undefined): number | null {
  if (!header) {
    return null;
  }
  const parsed = Date.parse(header);
  if (!Number.isFinite(parsed)) {
    return null;
  }
  perfToServerOffsetMs = parsed - monotonicNowMs();

  return parsed;
}

/** Current server time in Unix epoch milliseconds, falling back to `Date.now()` before any response is seen. */
export function serverNowMs(): number {
  return perfToServerOffsetMs === null ? Date.now() : monotonicNowMs() + perfToServerOffsetMs;
}

export function hasServerTime(): boolean {
  return perfToServerOffsetMs !== null;
}

export function resetServerTime(): void {
  perfToServerOffsetMs = null;
}

export function resendDeadlineMs(cooldownSeconds = OTP_RESEND_COOLDOWN_SECONDS): number {
  return serverNowMs() + cooldownSeconds * 1000;
}

export function resendSecondsRemaining(
  deadlineServerMs: number | null,
  nowServerMs = serverNowMs(),
): number {
  if (deadlineServerMs === null) {
    return 0;
  }

  return Math.max(0, Math.ceil((deadlineServerMs - nowServerMs) / 1000));
}

export function formatCountdown(seconds: number): string {
  const clamped = Math.max(0, Math.ceil(seconds));
  const minutes = Math.floor(clamped / 60)
    .toString()
    .padStart(2, "0");
  const remainder = (clamped % 60).toString().padStart(2, "0");

  return `${minutes}:${remainder}`;
}

/** A wait in words: `45 s`, `1 minute`, `15 minutes`. */
export function waitText(seconds: number): string {
  if (seconds < 60) {
    return `${seconds} s`;
  }
  const minutes = Math.ceil(seconds / 60);

  return minutes === 1 ? "1 minute" : `${minutes} minutes`;
}
