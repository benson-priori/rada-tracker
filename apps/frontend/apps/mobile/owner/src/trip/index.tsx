import { can } from "@rada/access";
import { brand } from "@rada/design-tokens";
import { formatTime } from "@rada/format";
import { partialReasons, trackView, tripRow } from "@rada/trips";
import { NativeError } from "@rada/ui-native";
import { type MapPin, NativeMap } from "@rada/ui-native/map";
import { useRoute } from "@react-navigation/native";
import { useCallback, useMemo } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { z } from "zod";

import { useOwnerSession } from "../context";
import { useOperationQuery, useTrackingServices } from "../map/data";
import { look, Note } from "../map/parts";

const TripParams = z.object({ tripId: z.guid() });

/** A trip drawn from the bus's own cleaned GPS track, never a routed line. */
export function TripScreen() {
  const { tripId } = TripParams.parse(useRoute().params);
  const session = useOwnerSession();
  const services = useTrackingServices();
  const track = useOperationQuery(
    "tripTrack",
    useCallback((signal: AbortSignal) => services.trips.track(tripId, signal), [services, tripId]),
  );
  const detail = useOperationQuery(
    "trip",
    useCallback((signal: AbortSignal) => services.trips.get(tripId, signal), [services, tripId]),
  );
  const view = track.data ? trackView(track.data) : null;
  const row = detail.data ? tripRow(detail.data) : null;
  const pins = useMemo<MapPin[]>(
    () => [
      ...(view?.start
        ? [
            {
              key: "start",
              lat: view.start.lat,
              lon: view.start.lon,
              color: brand.navy,
              title: row ? `${row.from} · ${row.started}` : "Start",
              description: `Departed ${formatTime(view.start.time)}`,
            },
          ]
        : []),
      ...(view?.end
        ? [
            {
              key: "end",
              lat: view.end.lat,
              lon: view.end.lon,
              color: brand.orange,
              title: row ? `${row.to} · ${row.ended}` : "End",
              description: `Last point ${formatTime(view.end.time)}`,
            },
          ]
        : []),
    ],
    [view, row],
  );
  const money = can(session.actor, "payments_view");
  const reasons = detail.data?.status === "short" ? partialReasons(detail.data) : [];

  return (
    <View style={styles.screen}>
      <NativeMap
        label={row ? `Trip map from ${row.from} to ${row.to}` : "Trip map"}
        pins={pins}
        {...(view && view.line.length > 1
          ? { line: { points: view.line, color: brand.navy } }
          : {})}
        emptyText={
          track.loading
            ? "Loading the trip…"
            : track.missing
              ? "Trip maps are not available yet."
              : "No trip data yet"
        }
        style={styles.map}
      />
      <ScrollView style={styles.sheet} contentContainerStyle={styles.sheetContent}>
        <NativeError error={track.error} />
        <NativeError error={detail.error} />
        {row ? (
          <>
            <Text style={look.title}>
              {row.from} → {row.to}
            </Text>
            <Text style={look.text}>
              {row.started} – {row.ended}
              {row.minutes ? ` · ${row.minutes}` : ""} · {row.distance}
            </Text>
            {money ? <Text style={look.text}>M-Pesa {row.mpesa}</Text> : null}
          </>
        ) : null}
        {view ? <Text style={look.eyebrow}>{view.completeness}</Text> : null}
        {reasons.map((reason) => (
          <Note key={reason}>{reason}</Note>
        ))}
        {view?.note ? <Note>{view.note}</Note> : null}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: brand.cream,
  },
  map: {
    flex: 1,
    borderRadius: 0,
  },
  sheet: {
    flexGrow: 0,
    maxHeight: "40%",
    borderTopLeftRadius: 22,
    borderTopRightRadius: 22,
    backgroundColor: brand.paper,
  },
  sheetContent: {
    gap: 6,
    padding: 16,
  },
});
