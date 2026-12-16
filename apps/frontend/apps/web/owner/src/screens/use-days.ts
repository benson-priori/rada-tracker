"use client";

import { type DaySpan, operatingDay, spanDays, spanEnding } from "@rada/format";
import { type DatedPage, pageBounds } from "@rada/reports";
import { useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OwnerServices } from "../services";

/**
 * The days a page stands on, from its earliest entry to the operating day now. Until the person moves it, and again
 * once they return to today, it ends on the operating day now, so a page left open moves on by itself at 03:00.
 */
export function useDays(services: OwnerServices, page: DatedPage, openingDays = 1) {
  const firsts = useResource(
    useCallback((signal: AbortSignal) => services.reports.firstDays(signal), [services]),
  );
  const bounds = pageBounds(firsts.data, page, operatingDay(new Date()));
  const [length, setLength] = useState(openingDays);
  const [chosen, setChosen] = useState<DaySpan | null>(null);
  const span = chosen ?? spanEnding(bounds.today, length, bounds);
  const choose = (next: DaySpan) => {
    setLength(spanDays(next));
    setChosen(next.to === bounds.today ? null : next);
  };

  return { span, bounds, choose, day: span.to, isToday: span.to === bounds.today };
}
