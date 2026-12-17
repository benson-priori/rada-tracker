import { alertLine } from "@rada/alerts";
import type {
  AlertOut,
  FleetStatusKind,
  FleetVehicleStatus,
  TripOut,
  VehicleDayFigures,
} from "@rada/contracts";
import { brand, brandFonts, statusColors } from "@rada/design-tokens";
import { whereLine } from "@rada/fleet";
import { formatTime } from "@rada/format";
import { drivenLine, tripRow } from "@rada/trips";
import type { PropsWithChildren, ReactNode } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

/** Standardized sticky screen header with SafeArea (iOS + Android) and a subtle non-blocking radar motif. */
export function ScreenHeader({
  title,
  subtitle,
  left,
  right,
  children,
}: {
  title: string;
  subtitle?: string | undefined;
  left?: ReactNode;
  right?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <SafeAreaView style={styles.screenHeaderSafe} edges={["top", "left", "right"]}>
      <View style={styles.screenHeaderBar}>
        {left ? <View style={styles.headerSide}>{left}</View> : null}
        <View style={styles.headerTitleWrap}>
          <Text accessibilityRole="header" style={styles.headerTitle} numberOfLines={1}>
            {title}
          </Text>
          {subtitle ? (
            <Text style={styles.headerSub} numberOfLines={1}>
              {subtitle}
            </Text>
          ) : null}
        </View>
        {right ? <View style={styles.headerSide}>{right}</View> : null}
      </View>
      {children ? <View style={styles.headerStickyExtra}>{children}</View> : null}
    </SafeAreaView>
  );
}

export function Section({
  title,
  action,
  onAction,
}: {
  title: string;
  action?: string;
  onAction?: () => void;
}) {
  return (
    <View style={styles.section}>
      <Text style={styles.sectionTitle} accessibilityRole="header">
        {title}
      </Text>
      {action && onAction ? (
        <Pressable accessibilityRole="button" onPress={onAction} hitSlop={8} style={styles.moreBtn}>
          <Text style={styles.more}>{action}</Text>
          <View style={styles.moreArrow} />
        </Pressable>
      ) : null}
    </View>
  );
}

export function Card({ children }: PropsWithChildren) {
  return <View style={styles.card}>{children}</View>;
}

/** Lean 2x2 bento KPI card shared between Home and Reports; scales long values cleanly without distorting. */
export function MetricCard({
  label,
  value,
  sub,
  icon,
  onPress,
  accessibilityLabel,
}: {
  label: string;
  value: string;
  sub?: string;
  icon: ReactNode;
  onPress?: () => void;
  accessibilityLabel?: string;
}) {
  const inner = (
    <>
      <View style={styles.metricText}>
        <Text style={styles.metricLabel} numberOfLines={1}>
          {label}
        </Text>
        <Text
          style={styles.metricValue}
          numberOfLines={1}
          adjustsFontSizeToFit
          minimumFontScale={0.65}
        >
          {value}
        </Text>
        {sub ? (
          <Text style={styles.metricSub} numberOfLines={1}>
            {sub}
          </Text>
        ) : null}
      </View>
      {icon}
    </>
  );

  if (onPress) {
    return (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={accessibilityLabel ?? `${label} ${value}`}
        onPress={onPress}
        style={styles.metricCard}
      >
        {inner}
      </Pressable>
    );
  }

  return <View style={styles.metricCard}>{inner}</View>;
}

export function StatusDot({ kind, size = 9 }: { kind: FleetStatusKind; size?: number }) {
  return (
    <View
      style={[
        styles.dot,
        { width: size, height: size, borderRadius: size / 2, backgroundColor: statusColors[kind] },
      ]}
    />
  );
}

export function Note({ children }: PropsWithChildren) {
  return <Text style={styles.note}>{children}</Text>;
}

export function Flag({ tone, children }: PropsWithChildren<{ tone: "bad" | "warn" }>) {
  return (
    <View style={[styles.flag, tone === "bad" ? styles.flagBad : styles.flagWarn]}>
      <Text style={tone === "bad" ? styles.flagTextBad : styles.flagText}>{children}</Text>
    </View>
  );
}

export function StatGrid({ items }: { items: readonly { label: string; value: string }[] }) {
  return (
    <View style={styles.grid}>
      {items.map((item) => (
        <View key={item.label} style={styles.stat}>
          <Text style={styles.statValue}>{item.value}</Text>
          <Text style={styles.statLabel}>{item.label}</Text>
        </View>
      ))}
    </View>
  );
}

export function VehicleRow({
  vehicle,
  day,
  when,
  onPress,
  onTrack,
}: {
  vehicle: FleetVehicleStatus;
  day: VehicleDayFigures | undefined;
  /** The day the figures are for, as `onDay` words it. */
  when: string;
  onPress: () => void;
  onTrack: () => void;
}) {
  const where = whereLine(vehicle);
  const driven = day ? drivenLine(day) : null;

  return (
    <View style={styles.row}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${vehicle.plate}, ${where}`}
        onPress={onPress}
        style={styles.rowMain}
      >
        <View style={styles.rowTop}>
          <Text style={styles.plate}>{vehicle.plate}</Text>
          {day && day.trips_done > 0 ? (
            <Text style={styles.rowFigure}>
              {day.trips_done} {day.trips_done === 1 ? "trip" : "trips"}
              {driven ? <Text style={styles.small}> · {driven}</Text> : null}
            </Text>
          ) : (
            <Text style={styles.small}>
              No trips {when}
              {driven ? ` · ${driven}` : null}
            </Text>
          )}
        </View>
        <View style={styles.rowMiddle}>
          <StatusDot kind={vehicle.status} />
          <Text style={styles.rowText} numberOfLines={1}>
            {where}
          </Text>
        </View>
      </Pressable>
      {vehicle.position ? <TrackButton plate={vehicle.plate} onPress={onTrack} /> : null}
    </View>
  );
}

export function TrackButton({ plate, onPress }: { plate: string; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Track ${plate} live`}
      onPress={onPress}
      hitSlop={4}
      style={styles.track}
    >
      <Text style={styles.trackText}>Track live</Text>
    </Pressable>
  );
}

export function TripRow({
  trip,
  plate,
  money,
  onPress,
}: {
  trip: TripOut;
  plate?: string;
  money: boolean;
  onPress: () => void;
}) {
  const row = tripRow(trip);

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${plate ? `${plate}, ` : ""}${row.from} to ${row.to}, ${row.started} to ${row.ended}. Show on map`}
      onPress={onPress}
      style={styles.trip}
    >
      <View style={styles.tripTop}>
        <Text style={styles.tripEnds} numberOfLines={2}>
          {plate ? `${plate} · ` : ""}
          {row.from} → {row.to}
        </Text>
        <View style={styles.rowEnd}>
          {money ? <Text style={styles.rowFigure}>{row.mpesa}</Text> : null}
          <Text style={styles.small}>{row.distance}</Text>
        </View>
      </View>
      <Text style={styles.small}>
        {row.started} – {row.ended}
        {row.minutes ? ` · ${row.minutes}` : ""} · {row.status}
      </Text>
    </Pressable>
  );
}

export function AlertRow({ alert, onPress }: { alert: AlertOut; onPress: (() => void) | null }) {
  const line = alertLine(alert);
  const body = (
    <>
      <View style={[styles.alertMark, alert.severity === "critical" ? styles.alertBad : null]} />
      <View style={styles.alertText}>
        <Text style={styles.rowFigure}>{line.title}</Text>
        <Text style={styles.small}>{line.text}</Text>
        <Text style={styles.small}>{formatTime(alert.last_seen_at)}</Text>
      </View>
    </>
  );

  return onPress ? (
    <Pressable
      accessibilityRole="button"
      accessibilityHint="Opens the vehicle"
      onPress={onPress}
      style={styles.alert}
    >
      {body}
    </Pressable>
  ) : (
    <View style={styles.alert}>{body}</View>
  );
}

export const look = StyleSheet.create({
  screen: {
    flexGrow: 1,
    padding: 12,
    gap: 10,
    backgroundColor: brand.cream,
  },
  eyebrow: {
    color: brand.muted,
    fontFamily: brandFonts.heading,
    fontSize: 12,
  },
  title: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 22,
  },
  plateLarge: {
    color: brand.navy,
    fontFamily: brandFonts.number,
    fontSize: 28,
    letterSpacing: 1,
  },
  text: {
    color: brand.navy,
    fontFamily: brandFonts.text,
    fontSize: 14,
  },
  muted: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 12,
  },
  chips: {
    flexDirection: "row",
    gap: 6,
  },
  chip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    minHeight: 34,
    paddingHorizontal: 12,
    borderRadius: 17,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.paper,
  },
  chipOn: {
    backgroundColor: brand.orange,
    borderColor: brand.orange,
  },
  chipText: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 13,
  },
  button: {
    minHeight: 40,
    paddingHorizontal: 14,
    borderRadius: 20,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: brand.orange,
  },
  buttonText: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 14,
  },
  number: {
    color: brand.navy,
    fontFamily: brandFonts.number,
    fontSize: 20,
  },
});

const styles = StyleSheet.create({
  screenHeaderSafe: {
    backgroundColor: brand.paper,
    borderBottomWidth: 1,
    borderBottomColor: brand.line,
  },
  screenHeaderBar: {
    minHeight: 50,
    paddingHorizontal: 14,
    paddingVertical: 6,
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  headerSide: {
    flexShrink: 0,
  },
  headerTitleWrap: {
    flex: 1,
    gap: 1,
  },
  headerTitle: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 18,
  },
  headerSub: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 12,
  },
  headerStickyExtra: {
    paddingHorizontal: 12,
    paddingBottom: 10,
    gap: 8,
  },
  section: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginTop: 6,
  },
  sectionTitle: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 16,
  },
  moreBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
  },
  more: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 13,
  },
  moreArrow: {
    width: 7,
    height: 7,
    borderTopWidth: 2,
    borderRightWidth: 2,
    borderColor: brand.navy,
    transform: [{ rotate: "45deg" }],
  },
  card: {
    backgroundColor: brand.paper,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: brand.line,
    padding: 12,
    gap: 8,
  },
  metricCard: {
    flexBasis: "48%",
    flexGrow: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
    paddingHorizontal: 11,
    paddingVertical: 10,
    borderRadius: 14,
    backgroundColor: brand.paper,
    borderWidth: 1,
    borderColor: brand.line,
  },
  metricText: { flex: 1, minWidth: 0, gap: 2 },
  metricLabel: { color: brand.navy, fontFamily: brandFonts.heading, fontSize: 12 },
  metricValue: { color: brand.navy, fontFamily: brandFonts.number, fontSize: 18 },
  metricSub: { color: brand.muted, fontFamily: brandFonts.text, fontSize: 10 },
  dot: {
    flexShrink: 0,
  },
  note: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 13,
    lineHeight: 19,
  },
  flag: {
    borderRadius: 12,
    padding: 10,
  },
  flagBad: {
    backgroundColor: brand.dangerSoft,
  },
  flagWarn: {
    backgroundColor: brand.warningSoft,
  },
  flagText: {
    color: brand.warning,
    fontFamily: brandFonts.heading,
    fontSize: 13,
    lineHeight: 19,
  },
  flagTextBad: {
    color: brand.danger,
    fontFamily: brandFonts.heading,
    fontSize: 13,
    lineHeight: 19,
  },
  grid: {
    flexDirection: "row",
    gap: 8,
  },
  stat: {
    flex: 1,
    gap: 2,
  },
  statValue: {
    color: brand.navy,
    fontFamily: brandFonts.number,
    fontSize: 20,
  },
  statLabel: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 12,
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    minHeight: 52,
    padding: 10,
    borderRadius: 14,
    backgroundColor: brand.paper,
    borderWidth: 1,
    borderColor: brand.line,
  },
  plate: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 15,
    letterSpacing: 0.4,
  },
  rowMain: {
    flex: 1,
    gap: 3,
    minHeight: 40,
    justifyContent: "center",
  },
  rowTop: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "baseline",
    justifyContent: "space-between",
    columnGap: 8,
  },
  track: {
    minHeight: 40,
    paddingHorizontal: 12,
    borderRadius: 20,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: brand.orange,
  },
  trackText: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 13,
  },
  rowMiddle: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  rowText: {
    flexShrink: 1,
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 13,
  },
  rowEnd: {
    alignItems: "flex-end",
  },
  rowFigure: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 14,
  },
  small: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 12,
  },
  trip: {
    gap: 3,
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: brand.line,
  },
  tripTop: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: 8,
  },
  tripEnds: {
    flex: 1,
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 14,
  },
  alert: {
    flexDirection: "row",
    gap: 10,
    padding: 11,
    borderRadius: 14,
    backgroundColor: brand.paper,
    borderWidth: 1,
    borderColor: brand.line,
  },
  alertMark: {
    width: 6,
    borderRadius: 3,
    backgroundColor: brand.orange,
  },
  alertBad: {
    backgroundColor: brand.danger,
  },
  alertText: {
    flex: 1,
    gap: 2,
  },
});
