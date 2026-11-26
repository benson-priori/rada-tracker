import { allSwitchedOff } from "@rada/alerts";
import type { AlertPreferencesOut } from "@rada/contracts";

export function alertsTitle(open: number): string {
  return open ? `${open} new` : "All caught up";
}

/** With every alert type switched off, an empty list is the switches, so it points the owner to Account. */
export function alertsEmptyText(preferences: AlertPreferencesOut | null): string {
  return allSwitchedOff(preferences)
    ? "No alerts. Turn alert types on in Account."
    : "No alerts right now.";
}
