const DAY_MS = 86_400_000;

/** Operating days as `YYYY-MM-DD`, both ends included. */
export interface DaySpan {
  from: string;
  to: string;
}

/** The days a page can show: `first` is its earliest entry, null while that is not known. */
export interface DayBounds {
  first: string | null;
  today: string;
}

export function addDays(day: string, delta: number): string {
  return new Date(Date.parse(`${day}T00:00:00Z`) + delta * DAY_MS).toISOString().slice(0, 10);
}

/** How many days a span covers, counting both ends. */
export function spanDays({ from, to }: DaySpan): number {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY_MS) + 1;
}

/** The span ending on `to`, cut at the page's earliest entry and at today. */
export function spanEnding(to: string, days: number, { first, today }: DayBounds): DaySpan {
  const floor = first !== null && first < today ? first : null;
  const last = to > today ? today : floor !== null && to < floor ? floor : to;
  const from = addDays(last, 1 - days);

  return { from: floor !== null && from < floor ? floor : from, to: last };
}

export function canStepBack({ from }: DaySpan, { first }: DayBounds): boolean {
  return first === null || from > first;
}

export function canStepForward({ to }: DaySpan, { today }: DayBounds): boolean {
  return to < today;
}

/** The same span one day earlier or later, its length kept, stopping at the earliest entry and at today. */
export function stepSpan(span: DaySpan, direction: -1 | 1, bounds: DayBounds): DaySpan {
  const allowed = direction === 1 ? canStepForward(span, bounds) : canStepBack(span, bounds);

  return allowed ? { from: addDays(span.from, direction), to: addDays(span.to, direction) } : span;
}

const dayFormat = new Intl.DateTimeFormat("en-KE", {
  timeZone: "UTC",
  weekday: "short",
  day: "numeric",
  month: "short",
  year: "numeric",
});

const namedDay = (day: string, today: string): string | null =>
  day === today ? "today" : day === addDays(today, -1) ? "yesterday" : null;

const writtenDay = (day: string): string => dayFormat.format(Date.parse(`${day}T00:00:00Z`));

/** A day inside a sentence or title: "Trips today", "Trips on Mon, 14 Dec 2026". */
export function onDay(day: string, today: string): string {
  return namedDay(day, today) ?? `on ${writtenDay(day)}`;
}

/** What a day control shows for the span it stands on. */
export function spanLabel({ from, to }: DaySpan, today: string): string {
  if (from !== to) {
    return `${writtenDay(from)} – ${writtenDay(to)}`;
  }
  const name = namedDay(to, today);

  return name ? `${name[0]?.toUpperCase()}${name.slice(1)} · ${writtenDay(to)}` : writtenDay(to);
}
