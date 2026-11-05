import { z } from "zod";

export const PAGE_SIZES = [10, 25, 50, 100] as const;
export const DEFAULT_PAGE_SIZE = 25;

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
  bounded?: boolean;
  limit?: number;
  total?: number;
}

/** The API caps these reads; it does not advertise a next-page cursor. */
export function boundedPage<T>(items: T[], limit: number): Page<T> {
  return { items, next_cursor: null, bounded: true, limit };
}

/** The API counts every row, so any page can be opened directly. */
export function numberedPage<T>(items: T[], total: number): Page<T> {
  return { items, next_cursor: null, total };
}

export function pageCount(rows: number, size: number): number {
  return Math.max(1, Math.ceil(rows / size));
}

/** The pages worth a link: the ends and the neighbours of `page`. A gap never hides a single page. */
export function pageLinks(page: number, last: number): (number | "gap")[] {
  const wanted = [...new Set([1, page - 1, page, page + 1, last])]
    .filter((value) => value >= 1 && value <= last)
    .sort((a, b) => a - b);

  return wanted.flatMap((value, index) => {
    const before = wanted[index - 1] ?? value - 1;
    if (value - before === 1) {
      return [value];
    }

    return value - before === 2 ? [before + 1, value] : ["gap" as const, value];
  });
}

export function pageRange(page: number, size: number, rows: number): string {
  if (!rows) {
    return "No results";
  }
  const from = (page - 1) * size + 1;

  return `Showing ${from}–${Math.min(from + size - 1, rows)} of ${rows}`;
}

export const ListParamsSchema = z
  .object({
    limit: z.number().int().min(1).max(100).default(50),
    offset: z.number().int().min(0).max(999_999_999).optional(),
    cursor: z.string().max(1000).optional(),
    q: z.string().trim().max(100).optional(),
    status: z.string().max(40).optional(),
    days: z.number().int().min(1).max(90).optional(),
  })
  .strict();

export type ListParams = z.input<typeof ListParamsSchema>;

export function pageQuery(params: ListParams = {}): Record<string, string | number> {
  const parsed = ListParamsSchema.parse(params);

  return Object.fromEntries(
    Object.entries(parsed).filter(([, value]) => value !== undefined),
  ) as Record<string, string | number>;
}
