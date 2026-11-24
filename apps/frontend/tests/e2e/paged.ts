/** What a numbered list answers: the rows of the page asked for, and how many there are in all. */
export function paged<T>(rows: readonly T[], query: URLSearchParams) {
  const offset = Number(query.get("offset") ?? 0);
  const limit = Number(query.get("limit") ?? rows.length);

  return { items: rows.slice(offset, offset + limit), total: rows.length };
}
