import { type ListParams, type Page, pageCount, pageRange } from "@rada/contracts";

/** How a page after the first is reached: by offset when the API counts every row, by cursor when it only links the next page. */
export type PageStep = Pick<ListParams, "offset" | "cursor">;

export function pageRequest(size: number, search: string, steps: readonly PageStep[]): ListParams {
  return { limit: size, ...(search ? { q: search } : {}), ...steps.at(-1) };
}

export function nextStep<T>(
  page: Page<T>,
  steps: readonly PageStep[],
  size: number,
): PageStep | null {
  if (page.total !== undefined) {
    const shown = steps.length + 1;

    return shown < pageCount(page.total, size) ? { offset: shown * size } : null;
  }

  return page.next_cursor ? { cursor: page.next_cursor } : null;
}

/** The steps to the new last page when a counted list shrank below the page shown; null when no move is needed. */
export function settledSteps<T>(
  page: Page<T>,
  steps: readonly PageStep[],
  size: number,
): PageStep[] | null {
  if (page.total === undefined) {
    return null;
  }
  const last = pageCount(page.total, size);
  if (steps.length < last) {
    return null;
  }

  return Array.from({ length: last - 1 }, (_, index) => ({ offset: (index + 1) * size }));
}

export function pageSummary<T>(
  page: Page<T> | null,
  steps: readonly PageStep[],
  size: number,
): string {
  if (!page) {
    return "";
  }
  if (page.bounded) {
    return `${page.items.length} ${page.items.length === 1 ? "result" : "results"} shown`;
  }

  return page.total === undefined
    ? `Page ${steps.length + 1}`
    : pageRange(steps.length + 1, size, page.total);
}
