export * from "./days";

const money = new Intl.NumberFormat("en-KE", {
  style: "currency",
  currency: "KES",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});

export function formatMoney(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) {
    return "Not available";
  }
  if (!Number.isSafeInteger(cents)) {
    return "Not available";
  }

  return money.format(cents / 100);
}

export function parseMoney(text: string): number | null {
  if (!/^\d{1,12}(?:\.\d{1,2})?$/.test(text.trim())) {
    return null;
  }
  const [whole = "0", fraction = ""] = text.trim().split(".");
  const cents = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"));

  return cents <= 10_000_000_000_000n ? Number(cents) : null;
}

export function formatDistance(metres: number | null | undefined): string {
  return metres === null || metres === undefined
    ? "Not available"
    : `${(metres / 1000).toFixed(1)} km`;
}

export function formatTime(instant: string | null | undefined): string {
  if (!instant || Number.isNaN(Date.parse(instant))) {
    return "Not available";
  }

  return new Intl.DateTimeFormat("en-KE", {
    timeZone: "Africa/Nairobi",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(instant));
}

export function formatDate(instant: string | null | undefined): string {
  if (!instant || Number.isNaN(Date.parse(instant))) {
    return "Not available";
  }

  return new Intl.DateTimeFormat("en-KE", {
    timeZone: "Africa/Nairobi",
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(new Date(instant));
}

const ACCOUNT_KINDS: Readonly<Record<string, string>> = {
  owner_user: "Owner account",
  technician: "Technician account",
  staff: "Staff account",
  support_grant: "Support access",
};

export function accountKindLabel(kind: string): string {
  return ACCOUNT_KINDS[kind] ?? "Not available";
}

const PAYMENT_TARGETS: Readonly<Record<string, string>> = {
  till: "Till number",
  paybill: "Paybill number",
};

export function paymentTargetLabel(kind: string | null, ref: string | null): string {
  if (!ref) {
    return "Not set";
  }
  const name = kind ? PAYMENT_TARGETS[kind] : undefined;

  return name ? `${name} ${ref}` : ref;
}

export type Tone = "positive" | "negative" | "warning" | "neutral";

const TRIP_STATUSES: ReadonlyMap<string, { label: string; tone: Tone }> = new Map([
  ["live", { label: "Live", tone: "positive" }],
  ["done", { label: "Completed", tone: "positive" }],
  ["short", { label: "Partial", tone: "warning" }],
]);

/** The database keeps done and short; the owner reads Completed and Partial. An unknown status shows as it comes. */
export function tripStatus(status: string): { label: string; tone: Tone } {
  return TRIP_STATUSES.get(status) ?? { label: status, tone: "neutral" };
}

const operatingDate = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Africa/Nairobi",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

/** The operating day runs 03:00 to 03:00 Nairobi, so 02:00 still belongs to the previous date. */
export function operatingDay(now: Date): string {
  return operatingDate.format(new Date(now.getTime() - 3 * 60 * 60 * 1000));
}
