import type { RulesPreviewDayOut } from "@rada/contracts";

const signed = (n: number, word: string) => `${n > 0 ? "+" : "−"}${Math.abs(n)} ${word}`;

/** What the proposal alone changes on one vehicle day: both sides replay the same positions on the same zones, so the
 * trips as shown never enter it. */
export function proposalChange(day: Pick<RulesPreviewDayOut, "current" | "proposed">): string {
  const trips = day.proposed.trips - day.current.trips;
  const done = day.proposed.done - day.current.done;
  if (trips === 0 && done === 0) {
    return "Same count";
  }

  return [trips ? signed(trips, "trips") : null, done ? signed(done, "done") : null]
    .filter(Boolean)
    .join(", ");
}

/** Names the zone sets the trips as shown were judged on when any differs from the preview's, else null: those trips
 * then differ from both replays partly because the zones changed, not only the rules. */
export function shownZonesNote(zoneSets: readonly number[], previewZoneSet: number): string | null {
  if (zoneSets.every((version) => version === previewZoneSet)) {
    return null;
  }

  return `on zones ${zoneSets.map((version) => `v${version}`).join(", ")}`;
}
