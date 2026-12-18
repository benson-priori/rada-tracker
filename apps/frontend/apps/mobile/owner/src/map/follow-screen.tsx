import { brand, brandFonts } from "@rada/design-tokens";
import { statusLabel, unknownReason } from "@rada/fleet";
import { NativeError } from "@rada/ui-native";
import { NativeMap } from "@rada/ui-native/map";
import { useRoute } from "@react-navigation/native";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Linking, Pressable, StyleSheet, Text, View } from "react-native";
import { z } from "zod";

import { TRACKER_SILENT_TEXT } from "../vehicle/flags";
import { useOperationQuery, useTrackingServices } from "./data";
import { emptyNote } from "./empty-note";
import { agoLine, directionsUrl, extendTrail, followFigures, followLine } from "./follow";
import { useBusStyles } from "./bus-style-store";
import { focusOn, pinLine, vehiclePins, zoneMarks } from "./layers";
import { useOpen } from "./open";
import { Flag, look, Note, StatGrid, StatusDot } from "./parts";
import { FOLLOWED_BUS_REFRESH_MS, FOLLOWED_TRIP_REFRESH_MS } from "./refresh";
import { vehicleTarget } from "./routes";

const FollowParams = z.object({ vehicleId: z.guid() });
const CLOCK_MS = 5_000;

function useClock(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), CLOCK_MS);

    return () => clearInterval(timer);
  }, []);

  return now;
}

/** One bus on the move: the map stays on it, its way so far is drawn behind it, and its figures sit below. */
export function FollowScreen() {
  const { vehicleId } = FollowParams.parse(useRoute().params);
  const services = useTrackingServices();
  const open = useOpen();
  const now = useClock();
  const status = useOperationQuery(
    "liveStatus",
    useCallback((signal: AbortSignal) => services.live.status(signal), [services]),
    { refreshEveryMs: FOLLOWED_BUS_REFRESH_MS },
  );
  const liveTrips = useOperationQuery(
    "liveTrips",
    useCallback((signal: AbortSignal) => services.trips.live(signal), [services]),
    { refreshEveryMs: FOLLOWED_TRIP_REFRESH_MS },
  );
  const layers = useOperationQuery(
    "liveLayers",
    useCallback((signal: AbortSignal) => services.live.layers(signal), [services]),
  );
  const trip = liveTrips.data?.items.find((item) => item.vehicle_id === vehicleId) ?? null;
  const tripId = trip?.id ?? null;
  const track = useOperationQuery(
    "tripTrack",
    useCallback(
      (signal: AbortSignal) =>
        tripId ? services.trips.track(tripId, signal) : Promise.resolve(null),
      [services, tripId],
    ),
  );
  const vehicle = status.data?.items.find((item) => item.vehicle_id === vehicleId) ?? null;
  const spot = vehicle?.position ?? null;

  const [trail, setTrail] = useState(() => extendTrail([], null));
  const longer = extendTrail(trail, spot);
  if (longer !== trail) {
    setTrail(longer);
  }
  const [traffic, setTraffic] = useState(true);
  const [following, setFollowing] = useState(true);
  const [viewKey, setViewKey] = useState(0);
  const { styles: busStyles } = useBusStyles();

  const pins = useMemo(
    () =>
      vehicle
        ? vehiclePins([vehicle], { styles: busStyles }).map((pin) => ({
            ...pin,
            glideMs: FOLLOWED_BUS_REFRESH_MS,
          }))
        : [],
    [vehicle, busStyles],
  );
  const focus = useMemo(() => focusOn(pins, vehicleId), [pins, vehicleId]);
  const zones = useMemo(() => zoneMarks(layers.data), [layers.data]);
  const line = useMemo(
    () => ({
      points: followLine(track.data, trail),
      color: brand.navy,
    }),
    [track.data, trail],
  );
  const figures = vehicle ? followFigures(vehicle, trip, now) : null;
  const plate = vehicle?.plate ?? "Vehicle";
  const followAgain = () => {
    setFollowing(true);
    setViewKey((key) => key + 1);
  };

  return (
    <View style={styles.screen}>
      <NativeMap
        label={`Live map of ${plate}`}
        pins={pins}
        zones={zones}
        line={line}
        focus={focus}
        traffic={traffic}
        viewKey={viewKey}
        onMovedByHand={() => setFollowing(false)}
        emptyText={emptyNote(status, {
          loading: "Loading the map…",
          missing: "The live map is not available yet.",
          empty: "Not on the map: no position reported.",
        })}
        style={styles.map}
      />
      <View style={styles.sheet}>
        <View style={styles.head}>
          <Text style={look.plateLarge} accessibilityRole="header">
            {plate}
          </Text>
          {vehicle ? (
            <View style={styles.status}>
              <StatusDot kind={vehicle.status} />
              <Text style={styles.statusText}>{statusLabel(vehicle.status)}</Text>
            </View>
          ) : null}
        </View>
        {vehicle ? <Text style={look.text}>{pinLine(vehicle)}</Text> : null}
        {spot ? <Note>{agoLine(spot.time, now)}</Note> : null}
        {vehicle?.status === "offline" ? <Flag tone="bad">{TRACKER_SILENT_TEXT}</Flag> : null}
        {vehicle?.status === "unknown" && unknownReason(vehicle) ? (
          <Note>{unknownReason(vehicle)}</Note>
        ) : null}
        {figures ? (
          <>
            <StatGrid items={figures.items} />
            <Note>{figures.trip}</Note>
          </>
        ) : null}
        <NativeError error={status.error} />
        <NativeError error={liveTrips.error} />
        <View style={styles.actions}>
          {spot && !following ? (
            <Pressable accessibilityRole="button" onPress={followAgain} style={look.button}>
              <Text style={look.buttonText}>Follow again</Text>
            </Pressable>
          ) : null}
          <Pressable
            accessibilityRole="switch"
            accessibilityState={{ checked: traffic }}
            onPress={() => setTraffic((on) => !on)}
            style={styles.quiet}
          >
            <Text style={look.buttonText}>{traffic ? "Hide traffic" : "Show traffic"}</Text>
          </Pressable>
          {spot ? (
            <Pressable
              accessibilityRole="link"
              onPress={() => void Linking.openURL(directionsUrl(spot))}
              style={styles.quiet}
            >
              <Text style={look.buttonText}>Directions in Google Maps</Text>
            </Pressable>
          ) : null}
          <Pressable
            accessibilityRole="button"
            onPress={() => open(vehicleTarget(vehicleId))}
            style={styles.quiet}
          >
            <Text style={look.buttonText}>Trips and money</Text>
          </Pressable>
        </View>
      </View>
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
    gap: 8,
    padding: 16,
    borderTopLeftRadius: 22,
    borderTopRightRadius: 22,
    backgroundColor: brand.paper,
  },
  head: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  status: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  statusText: {
    color: brand.navy,
    fontSize: 16,
    fontFamily: brandFonts.heading,
  },
  actions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  quiet: {
    minHeight: 40,
    paddingHorizontal: 14,
    borderRadius: 20,
    borderWidth: 1,
    borderColor: brand.navy,
    alignItems: "center",
    justifyContent: "center",
  },
});
