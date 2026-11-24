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
