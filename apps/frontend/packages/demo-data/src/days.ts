import type { ApiRequest } from "@rada/api-client";
import { addDays } from "@rada/format";

type Row = Record<string, unknown>;

/** The fixture rows repeated over the days asked for, from the sample's first day up to the day asked for. */
export function sampleDays(
  rows: readonly Row[],
  query: NonNullable<ApiRequest["query"]>,
  first: string,
  today: string,
): Row[] {
  const patterns = [...new Set(rows.map((row) => String(row.day)))].map((day) =>
    rows.filter((row) => row.day === day),
  );
  const to = String(query.to ?? today);
  const start = addDays(to, 1 - Number(query.days ?? 7));
  const found: Row[] = [];
  for (
    let day = start > first ? start : first;
    day <= to && patterns.length;
    day = addDays(day, 1)
  ) {
    const pattern = patterns[(Date.parse(day) / 86_400_000) % patterns.length] ?? [];
    found.push(...pattern.map((row) => ({ ...row, day })));
  }

  return found;
}
