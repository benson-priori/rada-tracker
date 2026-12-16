import { type DayBounds, type DaySpan, spanDays, spanEnding } from "@rada/format";
import { createReportsGateway, type DatedPage, pageBounds } from "@rada/reports";
import { useCallback, useMemo, useState } from "react";

import { useOwnerSession } from "../context";
import { today, useOperationQuery } from "../map/data";

/** The days one page can show, from its earliest entry to the operating day now. */
export function useDayBounds(page: DatedPage): DayBounds {
  const { http } = useOwnerSession();
  const reports = useMemo(() => createReportsGateway(http), [http]);
  const firsts = useOperationQuery(
    "firstDays",
    useCallback((signal: AbortSignal) => reports.firstDays(signal), [reports]),
  );

  return pageBounds(firsts.data, page, today());
}

/**
 * The days a screen stands on. Until the person moves it, and again once they return to today, it ends on the
 * operating day now, so a screen left open moves on by itself at 03:00. `opensOn` is the day to start on when it was
 * opened from another screen standing on an earlier day.
 */
export function useDays(page: DatedPage, opensOn?: string) {
  const bounds = useDayBounds(page);
  const [length, setLength] = useState(1);
  const [chosen, setChosen] = useState<DaySpan | null>(() =>
    opensOn && opensOn < bounds.today ? { from: opensOn, to: opensOn } : null,
  );
  const span = chosen ?? spanEnding(bounds.today, length, bounds);
  const choose = (next: DaySpan) => {
    const days = spanDays(next);
    setLength(days);
    setChosen(next.to === bounds.today ? null : next);
  };

  return { span, bounds, choose, day: span.to, isToday: span.to === bounds.today };
}
