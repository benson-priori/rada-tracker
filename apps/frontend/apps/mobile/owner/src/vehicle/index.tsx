import { can } from "@rada/access";
import { brand, brandFonts, statusColors } from "@rada/design-tokens";
import { statusLabel, unknownReason } from "@rada/fleet";
import { onDay } from "@rada/format";
import { dayLines, kmSplit } from "@rada/trips";
import { NativeError } from "@rada/ui-native";
import { NativeMap } from "@rada/ui-native/map";
import { useRoute } from "@react-navigation/native";
import { useCallback, useMemo } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { z } from "zod";

import { useOwnerSession } from "../context";
import { DayBar } from "../days/day-bar";
import { useDays } from "../days/use-days";
import { busStyleFor } from "../map/bus-looks";
import { useBusStyles } from "../map/bus-style-store";
import { useCanOpenMoney, useOperationQuery, useTrackingServices } from "../map/data";
import { emptyNote } from "../map/empty-note";
import { pinLine, vehiclePins, zoneMarks } from "../map/layers";
import { useOpen } from "../map/open";
import { Card, Flag, look, Note, Section, StatGrid, StatusDot, TripRow } from "../map/parts";
import { WATCHED_MAP_REFRESH_MS } from "../map/refresh";
import { followTarget, moneyTarget, tripTarget } from "../map/routes";
import { idleFlag, idleQuery, TRACKER_SILENT_TEXT } from "./flags";
import { BusLookPicker } from "./look-picker";

const VehicleParams = z.object({ vehicleId: z.guid(), day: z.iso.date().optional() });
const DAY_TRIPS = 50;

/** One bus: its state now, a day's money and trips, and a trip map one tap away. */
export function VehicleScreen() {
  const { vehicleId, day: opensOn } = VehicleParams.parse(useRoute().params);
  const session = useOwnerSession();
  const services = useTrackingServices();
  const open = useOpen();
  const { day, span, bounds, choose, isToday } = useDays("reports", opensOn);
  const when = onDay(day, bounds.today);
  const status = useOperationQuery(
    "liveStatus",
    useCallback((signal: AbortSignal) => services.live.status(signal), [services]),
    { refreshEveryMs: WATCHED_MAP_REFRESH_MS },
  );
  const layers = useOperationQuery(
    "liveLayers",
    useCallback((signal: AbortSignal) => services.live.layers(signal), [services]),
  );
  const summary = useOperationQuery(
    "daySummary",
    useCallback(
      (signal: AbortSignal) => services.trips.daySummary(day, vehicleId, signal),
      [services, day, vehicleId],
    ),
  );
  const trips = useOperationQuery(
    "trips",
    useCallback(
      (signal: AbortSignal) => services.trips.list(day, { vehicleId, limit: DAY_TRIPS }, signal),
      [services, day, vehicleId],
    ),
  );
  const alerts = useOperationQuery(
    "alerts",
    useCallback(
      (signal: AbortSignal) => services.alerts.list({ limit: 1 }, signal, idleQuery(vehicleId)),
      [services, vehicleId],
    ),
  );
  const vehicle = status.data?.items.find((item) => item.vehicle_id === vehicleId);
  const figures = summary.data?.vehicles.find((item) => item.vehicle_id === vehicleId);
  const lines = figures ? dayLines(figures) : null;
  const split = figures ? kmSplit(figures) : null;
  const { styles: busStyles, choose: chooseLook } = useBusStyles();
  const pins = useMemo(
    () => (vehicle ? vehiclePins([vehicle], { styles: busStyles }) : []),
    [vehicle, busStyles],
  );
  const zones = useMemo(() => zoneMarks(layers.data), [layers.data]);
  const idle = vehicle ? idleFlag(vehicle, alerts.data?.items ?? []) : null;
  const plate = vehicle?.plate ?? figures?.plate ?? trips.data?.items[0]?.plate ?? "Vehicle";
  const money = can(session.actor, "payments_view");
  const canOpenMoney = useCanOpenMoney();
  const reload = () => {
    status.reload();
    layers.reload();
    summary.reload();
    trips.reload();
    alerts.reload();
  };

  return (
    <ScrollView
      contentContainerStyle={look.screen}
      refreshControl={<RefreshControl refreshing={status.loading} onRefresh={reload} />}
    >
      <Text style={look.plateLarge} accessibilityRole="header">
        {plate}
      </Text>
      {vehicle ? (
        <View style={styles.status}>
          <StatusDot kind={vehicle.status} size={12} />
          <Text style={styles.statusText}>{statusLabel(vehicle.status)}</Text>
        </View>
      ) : null}
      {vehicle?.status === "offline" ? <Flag tone="bad">{TRACKER_SILENT_TEXT}</Flag> : null}
      {vehicle?.status === "unknown" && unknownReason(vehicle) ? (
        <Note>{unknownReason(vehicle)}</Note>
      ) : null}
      <NativeError error={status.error} />

      <DayBar span={span} bounds={bounds} onChange={choose} />
      <Card>
        {lines ? (
          <>
            {lines.mpesa ? (
              <Pressable
                accessibilityRole={canOpenMoney && isToday ? "button" : "text"}
                disabled={!canOpenMoney || !isToday}
                onPress={() => open(moneyTarget)}
              >
                <Text style={look.eyebrow}>M-Pesa {when}</Text>
                <Text style={styles.amount}>{lines.mpesa}</Text>
              </Pressable>
            ) : null}
            {split ? (
              <View
                accessible
                accessibilityLabel={`${split.driven} km driven ${when}, ${split.onTripsPercent}% on trips, ${split.otherKm} km of other moves`}
              >
                <Text style={look.eyebrow}>Driven {when}</Text>
                <Text style={styles.amount}>
                  {split.driven} km{" "}
                  <Text style={styles.share}>{split.onTripsPercent}% on trips</Text>
                </Text>
                <View style={styles.track}>
                  <View style={[styles.fill, { width: `${split.onTripsPercent}%` }]} />
                </View>
                <Text style={styles.share}>Other moves {split.otherKm} km</Text>
              </View>
            ) : null}
            <StatGrid
              items={[
                { label: "Trips", value: lines.trips },
                { label: "Km driven", value: lines.kmDriven },
                ...(lines.perTrip ? [{ label: "KSh per trip", value: lines.perTrip }] : []),
              ]}
            />
          </>
        ) : (
          <Note>
            {emptyNote(summary, {
              loading: "Loading the day's figures…",
              missing: "The day's figures are not available yet.",
              empty: "No trip data yet",
            })}
          </Note>
        )}
        <NativeError error={summary.error} />
      </Card>

      <Section title="Right now" />
      <Card>
        <NativeMap
          label={`Map of ${plate} now`}
          pins={pins}
          zones={zones}
          minSpan={0.012}
          emptyText={emptyNote(status, {
            loading: "Loading the map…",
            missing: "The live map is not available yet.",
            empty: "Not on the map: no position reported.",
          })}
          style={styles.map}
        />
        {vehicle ? <Text style={look.text}>{pinLine(vehicle)}</Text> : null}
        {idle ? <Flag tone="warn">{idle}</Flag> : null}
        {vehicle?.position ? (
          <Pressable
            accessibilityRole="button"
            onPress={() => open(followTarget(vehicleId))}
            style={look.button}
          >
            <Text style={look.buttonText}>Track live</Text>
          </Pressable>
        ) : null}
      </Card>

      {vehicle ? (
        <>
          <Section title="Look on the map" />
          <Card>
            <BusLookPicker
              style={busStyleFor(busStyles, vehicleId)}
              statusColor={statusColors[vehicle.status]}
              onChoose={(style) => void chooseLook(vehicleId, style)}
            />
          </Card>
        </>
      ) : null}

      <Section title={`Trips ${when}`} />
      <Card>
        {trips.data?.items.length ? (
          trips.data.items.map((trip) => (
            <TripRow
              key={trip.id}
              trip={trip}
              money={money}
              onPress={() => open(tripTarget(trip))}
            />
          ))
        ) : (
          <Note>{emptyNote(trips, { loading: "Loading trips…", empty: "No trip data yet" })}</Note>
        )}
        {trips.data?.next_cursor ? (
          <Note>Showing the latest {DAY_TRIPS} trips of the day.</Note>
        ) : null}
        <NativeError error={trips.error} />
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  status: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  statusText: {
    color: brand.navy,
    fontSize: 20,
    fontFamily: brandFonts.heading,
  },
  amount: {
    color: brand.navy,
    fontSize: 32,
    fontFamily: brandFonts.number,
  },
  share: {
    color: brand.muted,
    fontSize: 14,
    fontFamily: brandFonts.text,
  },
  track: {
    height: 8,
    marginVertical: 6,
    borderRadius: 4,
    overflow: "hidden",
    backgroundColor: brand.line,
  },
  fill: {
    height: 8,
    backgroundColor: brand.orange,
  },
  map: {
    height: 200,
  },
});
