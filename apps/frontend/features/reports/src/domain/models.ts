import type { FirstDaysOut } from "@rada/contracts";
import type { DayBounds } from "@rada/format";

export type { FleetDayOut } from "@rada/contracts";

/** Pages a person can move through by day; each starts at its own earliest entry. */
export type DatedPage = "trips" | "payments" | "reports";

/** The days `page` can show. With no entry yet that is today alone; with `firsts` unread the start is not known. */
export function pageBounds(firsts: FirstDaysOut | null, page: DatedPage, today: string): DayBounds {
  return { first: firsts ? (firsts[`${page}_from`] ?? today) : null, today };
}
