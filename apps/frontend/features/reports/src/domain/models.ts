export type { FleetDayOut } from "@rada/contracts";

/** The day a report may end on: a real calendar date no later than today's operating day, else null. */
export function reportEndDate(value: string, today: string): string | null {
  const parsed = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) {
    return null;
  }

  return value <= today ? value : null;
}
