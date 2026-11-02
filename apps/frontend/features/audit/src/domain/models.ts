import type { AuditEntryOut } from "@rada/contracts";

export type { AuditEntryOut };

const VALUE_MAX = 120;
const DETAILS_MAX = 400;

const clip = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, max - 1)}…` : text;

function valueText(value: unknown): string {
  if (value === null || value === undefined) {
    return "none";
  }
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }

  return JSON.stringify(value) ?? "";
}

/** The entry's free-form details as one line of plain text, for a screen that renders it as text and never as markup. */
export function auditDetails(meta: AuditEntryOut["meta"]): string {
  const text = Object.entries(meta)
    .map(([key, value]) => `${key.replaceAll("_", " ")}: ${clip(valueText(value), VALUE_MAX)}`)
    .join("; ");

  return text ? clip(text, DETAILS_MAX) : "No details";
}

export function auditActionLabel(what: string): string {
  return what.split(".").join(" · ").replaceAll("_", " ");
}

export function auditActorLabel(actor: string | null): string {
  return actor ? `Account ${actor.slice(0, 8)}` : "Rada system";
}

export function auditTenantLabel(tenant: string | null): string {
  return tenant ? `Fleet ${tenant.slice(0, 8)}` : "Platform";
}

const WHAT = /^[a-z0-9_.]{1,64}$/;

/** What the office typed as an action filter, in the API's form, or null when it cannot be one. */
export function auditActionFilter(typed: string): string | null {
  const what = typed.trim().toLowerCase().replaceAll(" ", "_");

  return WHAT.test(what) ? what : null;
}
