import type { AlertRulesIn, AlertRulesOut } from "@rada/contracts";

export type { AlertRulesIn, AlertRulesOut } from "@rada/contracts";

export type AlertRuleName = Exclude<keyof AlertRulesIn, "expected_version">;

export interface AlertRuleField {
  name: AlertRuleName;
  group: string;
  label: string;
  unit: string;
  kind: "count" | "clock";
  min: number;
  max: number;
}

const CLOCK = /^([01][0-9]|2[0-3]):[0-5][0-9]$/;
const WHOLE = /^[0-9]{1,7}$/;

/** Every threshold of the alert rules, in the order the office shows them. The ranges repeat the database's checks
 * so a slip is named before saving; the database stays the judge. */
export const ALERT_RULE_FIELDS: readonly AlertRuleField[] = [
  {
    name: "tracker_silent_minutes",
    group: "Tracker silent",
    label: "Alert when a running vehicle's tracker has been silent for",
    unit: "minutes",
    kind: "count",
    min: 10,
    max: 1440,
  },
  {
    name: "tracker_parked_minutes",
    group: "Tracker silent",
    label: "Alert when a parked vehicle's tracker has been silent for",
    unit: "minutes",
    kind: "count",
    min: 10,
    max: 1440,
  },
  {
    name: "tracker_power_lost_volts",
    group: "Tracker silent",
    label: "Say the tracker lost power when its last report showed less than",
    unit: "volts",
    kind: "count",
    min: 1,
    max: 20,
  },
  {
    name: "idle_factor_pct",
    group: "Idle at a terminus",
    label: "Alert when a vehicle has waited longer than this share of the usual wait",
    unit: "%",
    kind: "count",
    min: 100,
    max: 1000,
  },
  {
    name: "idle_min_minutes",
    group: "Idle at a terminus",
    label: "But never before it has waited",
    unit: "minutes",
    kind: "count",
    min: 5,
    max: 600,
  },
  {
    name: "idle_min_samples",
    group: "Idle at a terminus",
    label: "Waits seen at a terminus before its usual wait is trusted",
    unit: "waits",
    kind: "count",
    min: 3,
    max: 1000,
  },
  {
    name: "idle_lookback_days",
    group: "Idle at a terminus",
    label: "Learn the usual wait from the last",
    unit: "days",
    kind: "count",
    min: 7,
    max: 90,
  },
  {
    name: "idle_day_start",
    group: "Idle at a terminus",
    label: "Alert from",
    unit: "Nairobi time",
    kind: "clock",
    min: 0,
    max: 1439,
  },
  {
    name: "idle_day_end",
    group: "Idle at a terminus",
    label: "Until",
    unit: "Nairobi time",
    kind: "clock",
    min: 0,
    max: 1439,
  },
];

/** A threshold as the office reads it: "30 minutes", "200 %", "05:00". */
export function alertRuleValue(rules: AlertRulesOut, field: AlertRuleField): string {
  const value = rules[field.name];

  return field.kind === "clock" ? String(value) : `${value} ${field.unit}`;
}

/** The form's starting text: the values in force. */
export function alertRuleDrafts(rules: AlertRulesOut): Record<AlertRuleName, string> {
  return Object.fromEntries(
    ALERT_RULE_FIELDS.map((field) => [field.name, String(rules[field.name])]),
  ) as Record<AlertRuleName, string>;
}

const minutesOf = (clock: string) => Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3));

/** The whole change to send over the version in force, or the problems to fix first. `changed` is false when every
 * value is the one in force, so nothing needs saving. */
export function alertRuleChange(
  inForce: AlertRulesOut,
  drafts: Readonly<Record<string, string>>,
): { body: AlertRulesIn | null; changed: boolean; problems: string[] } {
  const problems: string[] = [];
  const values: Record<string, string | number> = {};
  for (const field of ALERT_RULE_FIELDS) {
    const text = (drafts[field.name] ?? "").trim();
    if (field.kind === "clock") {
      if (!CLOCK.test(text)) {
        problems.push(`${field.label}: write a time of day like 05:00.`);
      }
      values[field.name] = text;
    } else if (!WHOLE.test(text)) {
      problems.push(`${field.label}: write a whole number of ${field.unit}.`);
    } else if (Number(text) < field.min || Number(text) > field.max) {
      problems.push(`${field.label}: between ${field.min} and ${field.max} ${field.unit}.`);
    } else {
      values[field.name] = Number(text);
    }
  }
  if (
    typeof values.tracker_silent_minutes === "number" &&
    typeof values.tracker_parked_minutes === "number" &&
    values.tracker_parked_minutes < values.tracker_silent_minutes
  ) {
    problems.push("A parked vehicle's tracker gets at least as long as a running one's.");
  }
  if (
    CLOCK.test(String(values.idle_day_start)) &&
    CLOCK.test(String(values.idle_day_end)) &&
    minutesOf(String(values.idle_day_start)) >= minutesOf(String(values.idle_day_end))
  ) {
    problems.push("The idle alerts start before they stop on the same day.");
  }
  if (problems.length > 0) {
    return { body: null, changed: false, problems };
  }
  const body = { expected_version: inForce.version, ...values } as AlertRulesIn;
  const changed = ALERT_RULE_FIELDS.some((field) => body[field.name] !== inForce[field.name]);

  return { body, changed, problems };
}

/** Plain words for the API's refusals of a change; null for any other error. */
export function alertRuleRefusal(code: string | null): string | null {
  if (code === "rules_stale") {
    return "Someone changed the alert rules while you were editing. The rules in force are shown again; check them and make your change once more.";
  }
  if (code === "rules_invalid") {
    return "Rada refused this change: a value is outside its allowed range or does not fit with the others. Nothing was saved.";
  }

  return null;
}
