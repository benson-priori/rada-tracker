"use client";

import {
  canStepBack,
  canStepForward,
  type DayBounds,
  type DaySpan,
  spanDays,
  spanEnding,
  stepSpan,
} from "@rada/format";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";

import { Button } from "./index";

/** A year being typed passes through 0002, 0020 and 0202; none of those is a day to load. */
const TYPING_FLOOR = "2000-01-01";

/** Moves a page one day at a time between its earliest entry and today; the dates can also be picked. */
export function DayBar({
  span,
  bounds,
  range = false,
  onChange,
}: {
  span: DaySpan;
  bounds: DayBounds;
  range?: boolean;
  onChange: (span: DaySpan) => void;
}) {
  const { from, to } = span;

  return (
    <div className="day-bar" role="group" aria-label="Days shown">
      <Button
        className="ghost"
        aria-label="One day back"
        disabled={!canStepBack(span, bounds)}
        onClick={() => onChange(stepSpan(span, -1, bounds))}
      >
        <ChevronLeft size={16} aria-hidden="true" />
      </Button>
      {range ? (
        <>
          <DayBox
            label="From"
            day={from}
            bounds={bounds}
            onPick={(day) => onChange({ from: day, to: day > to ? day : to })}
          />
          <DayBox
            label="To"
            day={to}
            bounds={bounds}
            onPick={(day) => onChange({ from: day < from ? day : from, to: day })}
          />
        </>
      ) : (
        <DayBox
          label="Operating day"
          day={to}
          bounds={bounds}
          onPick={(day) => onChange({ from: day, to: day })}
        />
      )}
      <Button
        className="ghost"
        aria-label="One day forward"
        disabled={!canStepForward(span, bounds)}
        onClick={() => onChange(stepSpan(span, 1, bounds))}
      >
        <ChevronRight size={16} aria-hidden="true" />
      </Button>
      <Button
        className="ghost"
        disabled={to === bounds.today}
        onClick={() => onChange(spanEnding(bounds.today, spanDays(span), bounds))}
      >
        Today
      </Button>
    </div>
  );
}

function DayBox({
  label,
  day,
  bounds: { first, today },
  onPick,
}: {
  label: string;
  day: string;
  bounds: DayBounds;
  onPick: (day: string) => void;
}) {
  const [typing, setTyping] = useState<string | null>(null);
  const earliest = first ?? TYPING_FLOOR;

  return (
    <label>
      {label}
      <input
        type="date"
        value={typing ?? day}
        min={earliest}
        max={today}
        required
        onChange={(event) => {
          const { value } = event.target;
          if (value < earliest) {
            setTyping(value);

            return;
          }
          setTyping(null);
          if (value <= today) {
            onPick(value);
          }
        }}
        onBlur={() => setTyping(null)}
      />
    </label>
  );
}
