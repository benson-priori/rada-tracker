import { brand, brandFonts } from "@rada/design-tokens";
import { useEffect, useMemo, useRef, useState } from "react";
import { type GestureResponderEvent, Modal, Pressable, StyleSheet, Text, View } from "react-native";

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;
const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"] as const;
const CELL_HEIGHT = 36;

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function parseYm(iso: string): { year: number; month: number } {
  const [y, m] = iso.split("-").map(Number);

  return {
    year: y && Number.isFinite(y) ? y : 2026,
    month: m && Number.isFinite(m) ? m - 1 : 0,
  };
}

/**
 * Branded calendar dropdown anchored below the date bar. A range is dragged within one month, or tapped: its first
 * day, then its last day in any month. Days before `minDate` and after `maxDate` cannot be picked.
 */
export function CalendarModal({
  visible,
  mode,
  selectedDate,
  rangeFrom,
  rangeTo,
  minDate,
  maxDate,
  anchorTop,
  onSelectSingle,
  onSelectRange,
  onClose,
}: {
  visible: boolean;
  mode: "single" | "range";
  selectedDate: string;
  rangeFrom: string;
  rangeTo: string;
  minDate: string | null;
  maxDate: string;
  anchorTop: number | null;
  onSelectSingle: (iso: string) => void;
  onSelectRange: (from: string, to: string) => void;
  onClose: () => void;
}) {
  const anchor = mode === "single" ? selectedDate || maxDate : rangeTo || maxDate;
  const [cursor, setCursor] = useState(() => parseYm(anchor));
  const [draftFrom, setDraftFrom] = useState(rangeFrom);
  const [draftTo, setDraftTo] = useState(rangeTo);
  const gridWidth = useRef(0);
  const dragOrigin = useRef<string | null>(null);
  const [firstTap, setFirstTap] = useState<string | null>(null);

  useEffect(() => {
    if (!visible) {
      return;
    }
    setCursor(parseYm(mode === "single" ? selectedDate || maxDate : rangeTo || maxDate));
    setDraftFrom(rangeFrom);
    setDraftTo(rangeTo);
    dragOrigin.current = null;
    setFirstTap(null);
  }, [visible, mode, selectedDate, rangeFrom, rangeTo, maxDate]);

  const cells = useMemo(() => {
    const firstDow = new Date(Date.UTC(cursor.year, cursor.month, 1)).getUTCDay();
    const totalDays = new Date(Date.UTC(cursor.year, cursor.month + 1, 0)).getUTCDate();
    const out: (string | null)[] = [];
    for (let i = 0; i < firstDow; i++) {
      out.push(null);
    }
    for (let d = 1; d <= totalDays; d++) {
      out.push(`${cursor.year}-${pad(cursor.month + 1)}-${pad(d)}`);
    }

    return out;
  }, [cursor]);

  const maxYm = parseYm(maxDate);
  const atMaxMonth =
    cursor.year > maxYm.year || (cursor.year === maxYm.year && cursor.month >= maxYm.month);
  const minYm = minDate === null ? null : parseYm(minDate);
  const atMinMonth =
    minYm !== null &&
    (cursor.year < minYm.year || (cursor.year === minYm.year && cursor.month <= minYm.month));
  const pickable = (iso: string) => iso <= maxDate && (minDate === null || iso >= minDate);

  const draft = (one: string, other: string) => {
    setDraftFrom(one < other ? one : other);
    setDraftTo(one < other ? other : one);
  };

  const shiftMonth = (delta: number) => {
    setCursor((prev) => {
      const m = prev.month + delta;
      const y = prev.year + Math.floor(m / 12);
      const nextMonth = ((m % 12) + 12) % 12;

      return { year: y, month: nextMonth };
    });
  };

  const cellFromEvent = (event: GestureResponderEvent): string | null => {
    if (gridWidth.current <= 0) {
      return null;
    }
    const { locationX, locationY } = event.nativeEvent;
    const col = Math.max(0, Math.min(6, Math.floor(locationX / (gridWidth.current / 7))));
    const row = Math.max(0, Math.floor(locationY / CELL_HEIGHT));
    const iso = cells[row * 7 + col] ?? null;

    return iso && pickable(iso) ? iso : null;
  };

  const handleTouchStart = (event: GestureResponderEvent) => {
    const iso = cellFromEvent(event);
    if (!iso) {
      return;
    }
    if (mode === "single") {
      onSelectSingle(iso);
      onClose();

      return;
    }
    if (firstTap) {
      draft(firstTap, iso);
      setFirstTap(null);

      return;
    }
    dragOrigin.current = iso;
    draft(iso, iso);
    setFirstTap(iso);
  };

  const handleTouchMove = (event: GestureResponderEvent) => {
    if (mode !== "range" || !dragOrigin.current) {
      return;
    }
    const iso = cellFromEvent(event);
    if (!iso || iso === dragOrigin.current) {
      return;
    }
    setFirstTap(null);
    draft(dragOrigin.current, iso);
  };

  return (
    <Modal transparent visible={visible} animationType="fade" onRequestClose={onClose}>
      <Pressable style={styles.bg} onPress={onClose}>
        <Pressable
          style={[
            styles.card,
            anchorTop !== null ? { marginTop: anchorTop } : styles.cardFallbackTop,
          ]}
          onPress={() => undefined}
        >
          <View style={styles.head}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Previous month"
              disabled={atMinMonth}
              onPress={() => shiftMonth(-1)}
              style={[styles.navBtn, atMinMonth && styles.disabled]}
            >
              <Text style={styles.navTxt}>‹</Text>
            </Pressable>
            <Text style={styles.monthTitle}>
              {MONTHS[cursor.month]} {cursor.year}
            </Text>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Next month"
              disabled={atMaxMonth}
              onPress={() => shiftMonth(1)}
              style={[styles.navBtn, atMaxMonth && styles.disabled]}
            >
              <Text style={styles.navTxt}>›</Text>
            </Pressable>
          </View>

          <View style={styles.weekRow}>
            {WEEKDAYS.map((w) => (
              <Text key={w} style={styles.weekLbl}>
                {w}
              </Text>
            ))}
          </View>

          <View
            style={styles.grid}
            onLayout={(e) => {
              gridWidth.current = e.nativeEvent.layout.width;
            }}
            onStartShouldSetResponder={() => true}
            onMoveShouldSetResponder={() => mode === "range"}
            onResponderGrant={handleTouchStart}
            onResponderMove={handleTouchMove}
            onResponderRelease={() => {
              dragOrigin.current = null;
            }}
          >
            {cells.map((iso, idx) => {
              if (!iso) {
                return <View key={`empty-${idx}`} style={styles.cell} />;
              }
              const isSelected =
                mode === "single" ? iso === selectedDate : iso === draftFrom || iso === draftTo;
              const inRange =
                mode === "range" && draftFrom && draftTo && iso > draftFrom && iso < draftTo;

              return (
                <View
                  key={iso}
                  style={[
                    styles.cell,
                    inRange ? styles.cellInRange : null,
                    isSelected ? styles.cellSelected : null,
                    pickable(iso) ? null : styles.disabled,
                  ]}
                >
                  <Text style={[styles.cellText, isSelected ? styles.cellTextSelected : null]}>
                    {Number(iso.slice(8, 10))}
                  </Text>
                </View>
              );
            })}
          </View>

          <View style={styles.foot}>
            {mode === "range" ? (
              <Text style={styles.rangeHint}>
                {firstTap ? `From ${firstTap}. Tap the last day.` : `${draftFrom} – ${draftTo}`}
              </Text>
            ) : (
              <View />
            )}
            <View style={styles.footActions}>
              <Pressable accessibilityRole="button" onPress={onClose} style={styles.cancelBtn}>
                <Text style={styles.cancelTxt}>Cancel</Text>
              </Pressable>
              {mode === "range" ? (
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    onSelectRange(draftFrom, draftTo);
                    onClose();
                  }}
                  style={styles.applyBtn}
                >
                  <Text style={styles.applyTxt}>Apply</Text>
                </Pressable>
              ) : null}
            </View>
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  bg: {
    flex: 1,
    paddingHorizontal: 12,
    backgroundColor: "rgba(3, 14, 84, 0.25)",
  },
  cardFallbackTop: {
    marginTop: 140,
  },
  card: {
    backgroundColor: brand.paper,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: brand.line,
    padding: 12,
    gap: 8,
    shadowColor: "#000",
    shadowOffset: { width: 0, height: 6 },
    shadowOpacity: 0.14,
    shadowRadius: 12,
    elevation: 6,
  },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  navBtn: {
    width: 30,
    height: 30,
    borderRadius: 10,
    backgroundColor: brand.cream,
    alignItems: "center",
    justifyContent: "center",
  },
  navTxt: { color: brand.navy, fontSize: 18, fontWeight: "700", lineHeight: 20 },
  monthTitle: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 14 },
  weekRow: { flexDirection: "row" },
  weekLbl: {
    flex: 1,
    textAlign: "center",
    color: brand.muted,
    fontFamily: brandFonts.heading,
    fontSize: 11,
  },
  grid: { flexDirection: "row", flexWrap: "wrap" },
  cell: {
    width: "14.28%",
    height: CELL_HEIGHT,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 10,
  },
  cellInRange: { backgroundColor: brand.navySoft, borderRadius: 0 },
  cellSelected: { backgroundColor: brand.orange },
  cellText: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 13 },
  cellTextSelected: { color: brand.navy },
  foot: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginTop: 4,
  },
  rangeHint: { color: brand.muted, fontFamily: brandFonts.heading, fontSize: 11 },
  footActions: { flexDirection: "row", gap: 8 },
  cancelBtn: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: brand.line,
  },
  cancelTxt: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 12 },
  applyBtn: {
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: 10,
    backgroundColor: brand.navy,
  },
  applyTxt: { color: brand.paper, fontFamily: brandFonts.heading, fontSize: 12 },
  disabled: { opacity: 0.35 },
});
