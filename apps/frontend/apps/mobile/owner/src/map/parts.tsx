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
import { tripRow } from "@rada/trips";
import type { PropsWithChildren } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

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
        <Pressable accessibilityRole="button" onPress={onAction} hitSlop={8}>
          <Text style={styles.more}>{action}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

export function Card({ children }: PropsWithChildren) {
  return <View style={styles.card}>{children}</View>;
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
  onPress,
}: {
  vehicle: FleetVehicleStatus;
  day: VehicleDayFigures | undefined;
  onPress: () => void;
}) {
  const where = whereLine(vehicle);

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${vehicle.plate}, ${where}`}
      onPress={onPress}
      style={styles.row}
    >
      <Text style={styles.plate}>{vehicle.plate}</Text>
      <View style={styles.rowMiddle}>
        <StatusDot kind={vehicle.status} />
        <Text style={styles.rowText} numberOfLines={1}>
          {where}
        </Text>
      </View>
      <View style={styles.rowEnd}>
        {day && day.trips_done > 0 ? (
          <>
            <Text style={styles.rowFigure}>{day.trips_done} trips</Text>
            <Text style={styles.small}>{(day.trip_distance_m / 1000).toFixed(1)} km</Text>
          </>
        ) : (
          <Text style={styles.small}>No trips today</Text>
        )}
      </View>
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
    padding: 16,
    gap: 12,
    backgroundColor: brand.cream,
  },
  eyebrow: {
    color: brand.muted,
    fontFamily: brandFonts.heading,
    fontSize: 13,
  },
  title: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 28,
  },
  plateLarge: {
    color: brand.navy,
    fontFamily: brandFonts.number,
    fontSize: 34,
    letterSpacing: 1,
  },
  text: {
    color: brand.navy,
    fontFamily: brandFonts.text,
    fontSize: 16,
  },
  muted: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 14,
  },
  chips: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  chip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    minHeight: 40,
    paddingHorizontal: 14,
    borderRadius: 20,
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
    fontSize: 15,
  },
  button: {
    minHeight: 44,
    paddingHorizontal: 16,
    borderRadius: 22,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: brand.orange,
  },
  buttonText: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 15,
  },
  number: {
    color: brand.navy,
    fontFamily: brandFonts.number,
    fontSize: 22,
  },
});

const styles = StyleSheet.create({
  section: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginTop: 12,
  },
  sectionTitle: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 19,
  },
  more: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 15,
    textDecorationLine: "underline",
  },
  card: {
    backgroundColor: brand.paper,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: brand.line,
    padding: 14,
    gap: 10,
  },
  dot: {
    flexShrink: 0,
  },
  note: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 15,
    lineHeight: 22,
  },
  flag: {
    borderRadius: 14,
    padding: 12,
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
    fontSize: 15,
    lineHeight: 21,
  },
  flagTextBad: {
    color: brand.danger,
    fontFamily: brandFonts.heading,
    fontSize: 15,
    lineHeight: 21,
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
    fontSize: 22,
  },
  statLabel: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 13,
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    minHeight: 60,
    padding: 12,
    borderRadius: 16,
    backgroundColor: brand.paper,
    borderWidth: 1,
    borderColor: brand.line,
  },
  plate: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 16,
    letterSpacing: 0.5,
  },
  rowMiddle: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  rowText: {
    flexShrink: 1,
    color: brand.navy,
    fontFamily: brandFonts.text,
    fontSize: 15,
  },
  rowEnd: {
    alignItems: "flex-end",
  },
  rowFigure: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 15,
  },
  small: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 13,
  },
  trip: {
    gap: 4,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: brand.line,
  },
  tripTop: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: 10,
  },
  tripEnds: {
    flex: 1,
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 15,
  },
  alert: {
    flexDirection: "row",
    gap: 12,
    padding: 14,
    borderRadius: 16,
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
