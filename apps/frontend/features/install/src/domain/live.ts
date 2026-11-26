import type { DeviceStatusOut, FixOut, IdentifyReplyOut } from "@rada/contracts";

/** Waits before each identify poll: about 90 s in all, longer than the listener's 60 s answer timeout. */
export const IDENTIFY_POLL_DELAYS_MS: readonly number[] = [
  1_500, 2_500, 4_000, 5_000, 8_000, 10_000, 12_000, 15_000, 15_000, 15_000,
];

const IDENTIFY_FINAL = new Set(["answered", "timeout", "expired", "cancelled"]);

export function identifySettled(reply: Pick<IdentifyReplyOut, "status">): boolean {
  return IDENTIFY_FINAL.has(reply.status);
}

export const LIVE_POLL_MS = 15_000;
const LIVE_POLL_MAX_MS = 120_000;

/** The wait before the next status read: the base interval, doubled per failure in a row, never under `retryAfterS`. */
export function nextLivePollMs(failures: number, retryAfterS: number | null = null): number {
  const backoff = Math.min(LIVE_POLL_MS * 2 ** Math.max(0, failures), LIVE_POLL_MAX_MS);

  return Math.max(backoff, (retryAfterS ?? 0) * 1000);
}

export const REPORT_FRESH_MS = 2 * 60_000;
const CLOCK_BEHIND_MS = 60_000;

export type TrackerFreshness = "reporting" | "quiet" | "connected" | "offline";

/** Ages are measured on the database's clock (`at`), never the phone's, so a wrong phone clock cannot hide a silent unit. */
export function trackerFreshness(status: DeviceStatusOut): {
  state: TrackerFreshness;
  ageMs: number | null;
  clockBehindMs: number | null;
} {
  const received = status.received_at ? Date.parse(status.received_at) : null;
  const ageMs = received === null ? null : Math.max(0, Date.parse(status.at) - received);
  const behind =
    received !== null && status.time ? Math.max(0, received - Date.parse(status.time)) : 0;
  const state =
    ageMs === null
      ? status.online
        ? "connected"
        : "offline"
      : ageMs <= REPORT_FRESH_MS
        ? "reporting"
        : "quiet";

  return {
    state,
    ageMs,
    clockBehindMs: behind > CLOCK_BEHIND_MS ? behind : null,
  };
}

/** `GET /jobs/{id}/positions` returns at most this many rows; a full page means more follow `since` its last time. */
export const JOB_POSITIONS_PAGE = 500;
export const RECENT_FIXES = 6;

/** The newest `keep` fixes, oldest first. Pages never repeat a row, so a fix is kept once per time and place. */
export function mergeFixes(
  previous: readonly FixOut[],
  incoming: readonly FixOut[],
  keep = RECENT_FIXES,
): FixOut[] {
  const seen = new Set<string>();
  const merged = [...previous, ...incoming]
    .filter((fix) => {
      const key = `${fix.time}|${fix.lat}|${fix.lon}`;
      if (seen.has(key)) {
        return false;
      }
      seen.add(key);

      return true;
    })
    .sort((a, b) => Date.parse(a.time) - Date.parse(b.time));

  return merged.slice(-keep);
}

const NAIROBI_OFFSET_MS = 3 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

export const JOB_DATE_CHOICES = ["any", "today", "week"] as const;

export type JobDateChoice = (typeof JOB_DATE_CHOICES)[number];

/** Bounds on `scheduled_for` for a quick choice, in Nairobi days (UTC+3 all year); the week starts on Monday. */
export function jobDateRange(choice: JobDateChoice, now: Date): { from?: string; to?: string } {
  if (choice === "any") {
    return {};
  }
  const local = now.getTime() + NAIROBI_OFFSET_MS;
  const today = Math.floor(local / DAY_MS) * DAY_MS - NAIROBI_OFFSET_MS;
  const start =
    choice === "today" ? today : today - ((new Date(local).getUTCDay() + 6) % 7) * DAY_MS;
  const days = choice === "today" ? 1 : 7;

  return {
    from: new Date(start).toISOString(),
    to: new Date(start + days * DAY_MS).toISOString(),
  };
}
