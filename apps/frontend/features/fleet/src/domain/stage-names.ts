import type {
  StageCandidateOut,
  StageOut,
  StageSuggestionOut,
  StageVersionOut,
} from "@rada/contracts";

/** The API's limits (`db/procs/fleet/220_stage_text.sql`); the forms hold to them, the API checks them again. */
export const STAGE_NAME_MAX = 60;
export const STAGE_NOTE_MAX = 300;
export const STAGE_ALIASES_MAX = 10;
export const STAGE_RADIUS_MIN = 20;
export const STAGE_RADIUS_MAX = 500;

export type SuggestionStatus = StageSuggestionOut["status"];
export type StageStatus = StageOut["status"];

export const SUGGESTION_STATUSES: readonly SuggestionStatus[] = [
  "open",
  "approved",
  "rejected",
  "withdrawn",
];

const tidy = (text: string) => text.trim().replace(/\s+/g, " ");

/** Other names typed one per comma or line, as the API keeps them: tidied, blanks and repeats of the name or of
 * each other (any case) dropped, in the order typed. */
export function aliasesFrom(text: string, name: string): string[] {
  const seen = new Set([tidy(name).toLowerCase()]);
  const kept: string[] = [];
  for (const part of text.split(/[,\n]/)) {
    const alias = tidy(part);
    if (alias && !seen.has(alias.toLowerCase())) {
      seen.add(alias.toLowerCase());
      kept.push(alias);
    }
  }

  return kept;
}

export function aliasesProblem(aliases: readonly string[]): string | null {
  if (aliases.length > STAGE_ALIASES_MAX) {
    return `Give at most ${STAGE_ALIASES_MAX} other names.`;
  }

  return aliases.some((alias) => alias.length > STAGE_NAME_MAX)
    ? `Keep each other name to ${STAGE_NAME_MAX} characters.`
    : null;
}

export function nameProblem(name: string): string | null {
  const shown = tidy(name);
  if (!shown) {
    return "Enter the name passengers use.";
  }

  return shown.length > STAGE_NAME_MAX ? `Keep the name to ${STAGE_NAME_MAX} characters.` : null;
}

export function radiusProblem(text: string): string | null {
  const value = Number(text);

  return text.trim() === "" ||
    !Number.isInteger(value) ||
    value < STAGE_RADIUS_MIN ||
    value > STAGE_RADIUS_MAX
    ? `The radius is a whole number of metres from ${STAGE_RADIUS_MIN} to ${STAGE_RADIUS_MAX}.`
    : null;
}

export interface StageForm {
  name: string;
  aliases: string;
  lat: string;
  lon: string;
  radius: string;
  reason: string;
}

export interface StageValues {
  name: string;
  aliases: string[];
  lat: number;
  lon: number;
  radius_m: number | null;
  reason: string;
}

const coordinate = (text: string, limit: number) => {
  const value = text.trim() === "" ? Number.NaN : Number(text);

  return Number.isFinite(value) && Math.abs(value) <= limit ? value : null;
};

/** A stage form as the API will judge it; a blank radius means the staff-set default, or is refused when an edit
 * must state it. */
export function readStageForm(
  form: StageForm,
  radiusRequired: boolean,
): { ok: true; value: StageValues } | { ok: false; problems: string[] } {
  const aliases = aliasesFrom(form.aliases, form.name);
  const lat = coordinate(form.lat, 90);
  const lon = coordinate(form.lon, 180);
  const reason = tidy(form.reason);
  const radiusGiven = form.radius.trim() !== "";
  const problems = [
    nameProblem(form.name),
    aliasesProblem(aliases),
    lat === null ? "Latitude is a number from -90 to 90." : null,
    lon === null ? "Longitude is a number from -180 to 180." : null,
    lat === 0 && lon === 0 ? "Give the place's position: 0, 0 is not a stage." : null,
    radiusGiven || radiusRequired ? radiusProblem(form.radius) : null,
    reason ? null : "Say where the name comes from or why it changes.",
    reason.length > STAGE_NOTE_MAX ? `Keep the reason to ${STAGE_NOTE_MAX} characters.` : null,
  ].filter((problem): problem is string => problem !== null);
  if (problems.length || lat === null || lon === null) {
    return { ok: false, problems };
  }

  return {
    ok: true,
    value: {
      name: tidy(form.name),
      aliases,
      lat,
      lon,
      radius_m: radiusGiven ? Number(form.radius) : null,
      reason,
    },
  };
}

const SUGGESTION_LABELS: Record<SuggestionStatus, string> = {
  open: "Waiting for Rada",
  approved: "Approved",
  rejected: "Not approved",
  withdrawn: "Withdrawn",
};

export const suggestionStatusLabel = (status: SuggestionStatus) => SUGGESTION_LABELS[status];

const SOURCE_LABELS: Record<StageOut["source"], string> = {
  customer: "Collected from customers",
  owner: "Suggested by a fleet",
  catalogue: "Digital Matatus 2019",
};

export const stageSourceLabel = (source: StageOut["source"]) => SOURCE_LABELS[source];

const CHANGE_LABELS: Record<StageVersionOut["change"], string> = {
  created: "Added",
  edited: "Edited",
  approved: "Approved from a fleet's suggestion",
  retired: "Retired",
  restored: "Restored",
};

export const stageChangeLabel = (change: StageVersionOut["change"]) => CHANGE_LABELS[change];

/** One line per name known near a place: an approved stage first, then a 2019 catalogue stop. */
export function candidateLine(candidate: StageCandidateOut): string {
  const kind =
    candidate.kind === "stage"
      ? candidate.covers
        ? "approved stage, covers this place"
        : "approved stage"
      : `Digital Matatus 2019 stop${candidate.stop_id ? ` ${candidate.stop_id}` : ""}`;

  return `${candidate.name}, ${candidate.distance_m} m away (${kind})`;
}

const REFUSALS: Record<string, string> = {
  suggestion_open:
    "This place already has a suggestion waiting for Rada. Withdraw it before suggesting another name.",
  suggestions_full:
    "Your fleet has 50 suggestions waiting for Rada. Wait for some to be decided, or withdraw some.",
  suggestion_state: "This suggestion has already been decided or withdrawn. Refresh the list.",
  suggestion_not_found: "This suggestion is no longer available. Refresh the list.",
  zone_not_found: "This zone is not in your fleet's published zones. Refresh the page.",
  stage_exists:
    "An active stage of this name already covers this place. Approve onto that stage instead.",
  stage_retired: "This stage is retired. Restore it before changing it.",
  stage_not_found: "This stage is no longer available. Refresh the list.",
  version_conflict: "Someone else changed this stage since you opened it. Refresh and try again.",
  version_required: "Choose the stage again: its version was not sent.",
  name_invalid:
    "Use letters, numbers and ordinary punctuation for the name, with no phone numbers.",
  note_invalid: "Use ordinary text for the note or reason, with no phone numbers.",
  aliases_invalid: `Give at most ${STAGE_ALIASES_MAX} other names, each up to ${STAGE_NAME_MAX} characters.`,
};

/** A sentence for a refusal the stage forms expect, or null for any other error. */
export const stageRefusal = (code: string | null | undefined): string | null =>
  (code && REFUSALS[code]) || null;
