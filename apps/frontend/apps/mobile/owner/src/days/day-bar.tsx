import { brand, brandFonts } from "@rada/design-tokens";
import {
  canStepBack,
  canStepForward,
  type DayBounds,
  type DaySpan,
  spanDays,
  spanEnding,
  spanLabel,
  stepSpan,
} from "@rada/format";
import { type ComponentRef, useRef, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { CalendarModal } from "./calendar";

/** Moves a screen one day at a time between its earliest entry and today; the date in the middle opens a calendar. */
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
  const bar = useRef<ComponentRef<typeof View>>(null);
  const [calendarTop, setCalendarTop] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const back = canStepBack(span, bounds);
  const forward = canStepForward(span, bounds);

  return (
    <View ref={bar} collapsable={false} style={styles.bar}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="One day back"
        accessibilityState={{ disabled: !back }}
        disabled={!back}
        hitSlop={HIT}
        onPress={() => onChange(stepSpan(span, -1, bounds))}
        style={[styles.arrow, back ? null : styles.off]}
      >
        <Text style={styles.arrowText}>‹</Text>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${spanLabel(span, bounds.today)}, open calendar`}
        onPress={() => {
          bar.current?.measureInWindow((_x, y, _width, height) => {
            setCalendarTop(y + height + 4);
            setOpen(true);
          });
        }}
        style={styles.middle}
      >
        <Text style={styles.label} numberOfLines={1} adjustsFontSizeToFit>
          {spanLabel(span, bounds.today)}
        </Text>
      </Pressable>
      {forward ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Back to today"
          hitSlop={HIT}
          onPress={() => onChange(spanEnding(bounds.today, spanDays(span), bounds))}
          style={styles.today}
        >
          <Text style={styles.todayText}>Today</Text>
        </Pressable>
      ) : null}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="One day forward"
        accessibilityState={{ disabled: !forward }}
        disabled={!forward}
        hitSlop={HIT}
        onPress={() => onChange(stepSpan(span, 1, bounds))}
        style={[styles.arrow, forward ? null : styles.off]}
      >
        <Text style={styles.arrowText}>›</Text>
      </Pressable>
      <CalendarModal
        visible={open}
        mode={range ? "range" : "single"}
        selectedDate={span.to}
        rangeFrom={span.from}
        rangeTo={span.to}
        minDate={bounds.first}
        maxDate={bounds.today}
        anchorTop={calendarTop}
        onSelectSingle={(day) => onChange({ from: day, to: day })}
        onSelectRange={(from, to) => onChange({ from, to })}
        onClose={() => setOpen(false)}
      />
    </View>
  );
}

const HIT = { top: 8, bottom: 8, left: 6, right: 6 };

const styles = StyleSheet.create({
  bar: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: brand.paper,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: brand.line,
    paddingHorizontal: 8,
    paddingVertical: 6,
  },
  arrow: {
    width: 34,
    height: 34,
    borderRadius: 10,
    backgroundColor: brand.cream,
    alignItems: "center",
    justifyContent: "center",
  },
  arrowText: { color: brand.navy, fontSize: 18, fontWeight: "700", lineHeight: 20 },
  off: { opacity: 0.4 },
  middle: { flex: 1, alignItems: "center", justifyContent: "center", minHeight: 34 },
  label: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 13 },
  today: {
    minHeight: 34,
    paddingHorizontal: 10,
    borderRadius: 10,
    backgroundColor: brand.navy,
    alignItems: "center",
    justifyContent: "center",
  },
  todayText: { color: brand.paper, fontFamily: brandFonts.heading, fontSize: 12 },
});
