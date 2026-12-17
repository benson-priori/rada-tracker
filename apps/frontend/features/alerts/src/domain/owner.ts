import type { AlertOut, AlertPreferencesOut } from "@rada/contracts";
import { formatTime } from "@rada/format";

export const IDLE_AT_TERMINUS = "idle_at_terminus";
export const TRACKER_SILENT = "tracker_silent";
const POWER_LOST = "power_lost";

export type AlertSwitch = keyof AlertPreferencesOut;

/** The alert types an owner can switch off in Account, in the order they are shown. */
export const ALERT_SWITCHES: ReadonlyArray<{ key: AlertSwitch; title: string; hint: string }> = [
  {
    key: "idle_at_terminus",
    title: "Idle at terminus",
    hint: "When a bus waits longer than usual",
  },
  {
    key: "tracker_silent",
    title: "Tracker not reporting",
    hint: "When a tracker stops sending data",
  },
];

/** The whole set to save after one switch changes: the API's PUT takes every field. */
export function withSwitch(
  current: AlertPreferencesOut,
  key: AlertSwitch,
  on: boolean,
): AlertPreferencesOut {
  return { ...current, [key]: on };
}

export function allSwitchedOff(preferences: AlertPreferencesOut | null): boolean {
  return Boolean(preferences && ALERT_SWITCHES.every(({ key }) => !preferences[key]));
}

type Shown = Pick<AlertOut, "kind" | "plate" | "place" | "since" | "reason" | "title" | "body">;

/** An alert row as the owner reads it, built from the alert's fields; kinds without owner wording keep the server's. */
export function alertLine(alert: Shown): { title: string; text: string } {
  const plate = alert.plate ?? "A vehicle";
  if (alert.kind === IDLE_AT_TERMINUS) {
    return {
      title: alert.place ? `${plate} idle at ${alert.place}` : `${plate} idle at a terminus`,
      text: alert.since
        ? `No trip since ${formatTime(alert.since)}`
        : "No trip for longer than usual",
    };
  }
  if (alert.kind === TRACKER_SILENT) {
    const report = alert.since ? `Last report ${formatTime(alert.since)}. ` : "";

    return {
      title: `${plate} not reporting`,
      text:
        alert.reason === POWER_LOST
          ? `The tracker lost power. ${report}Check its wiring and the bus battery`
          : `${report}Check or relink the tracker`,
    };
  }

  return { title: alert.title, text: alert.body };
}
