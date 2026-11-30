import { ApiError } from "./client";

export const POLL_MAX_MS = 300_000;

/** The wait before the next poll: the interval while healthy, doubling per failure up to the cap, with jitter below it. */
export function pollDelay(intervalMs: number, failures: number, random: number): number {
  const base = Math.min(intervalMs * 2 ** Math.max(0, failures), POLL_MAX_MS);

  return Math.round(base * (0.75 + 0.25 * Math.min(1, Math.max(0, random))));
}

/** Whether a failed poll is worth repeating: no status (network or timeout), 408, 429 or a server error. */
export function pollRetryable(status: number | undefined): boolean {
  return status === undefined || status === 408 || status === 429 || status >= 500;
}

/**
 * The wait before polling again after `failures` failed polls in a row, the last of them `error`, or null to stop
 * until the person reloads. A refusal that names its own wait is waited out in full: a rate limit for its seconds, and
 * the daily allowance until the next operating day, so a screen left open never spends calls that will be refused.
 */
export function pollDelayAfter(
  error: unknown,
  intervalMs: number,
  failures: number,
  random: number,
): number | null {
  const answer = error instanceof ApiError ? error : null;
  if (!pollRetryable(answer?.status)) {
    return null;
  }

  return Math.max(pollDelay(intervalMs, failures, random), (answer?.retryAfter ?? 0) * 1_000);
}
