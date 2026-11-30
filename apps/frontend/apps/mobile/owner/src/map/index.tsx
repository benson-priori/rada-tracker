import { offMapLine, splitByMap } from "@rada/fleet";
import { NativeError } from "@rada/ui-native";
import { NativeMap } from "@rada/ui-native/map";
import { useRoute } from "@react-navigation/native";
import { useCallback, useMemo } from "react";
import { StyleSheet, Text, View } from "react-native";
import { z } from "zod";

const FullMapParams = z.object({ vehicleId: z.guid().optional() }).optional();

import { brand, brandFonts } from "@rada/design-tokens";

import { useOperationQuery, useTrackingServices } from "./data";
import { checkpoints, focusOn, vehiclePins, zoneMarks } from "./layers";
import { useOpen } from "./open";
import { WATCHED_MAP_REFRESH_MS } from "./refresh";
import { vehicleTarget } from "./routes";

/**
 * The whole fleet on one map, with every vehicle that has no reported position named below it. Opened for one bus,
 * it starts centred on that bus.
 */
export function FullMapScreen() {
  const focusId = FullMapParams.safeParse(useRoute().params).data?.vehicleId ?? null;
  const services = useTrackingServices();
  const open = useOpen();
  const status = useOperationQuery(
    "liveStatus",
    useCallback((signal: AbortSignal) => services.live.status(signal), [services]),
    { refreshEveryMs: WATCHED_MAP_REFRESH_MS },
  );
  const layers = useOperationQuery(
    "liveLayers",
    useCallback((signal: AbortSignal) => services.live.layers(signal), [services]),
  );
  const items = useMemo(() => status.data?.items ?? [], [status.data]);
  const pins = useMemo(
    () => vehiclePins(items, (vehicleId) => open(vehicleTarget(vehicleId))),
    [items, open],
  );
  const zones = useMemo(() => zoneMarks(layers.data), [layers.data]);
  const marks = useMemo(() => checkpoints(layers.data), [layers.data]);
  const offMap = offMapLine(splitByMap(items).offMap);
  const focus = useMemo(() => focusOn(pins, focusId), [pins, focusId]);

  return (
    <View style={styles.screen}>
      <NativeMap
        label="Map of your fleet"
        pins={pins}
        zones={zones}
        checkpoints={marks}
        focus={focus}
        emptyText={
          status.loading
            ? "Loading the map…"
            : status.missing
              ? "The live map is not available yet."
              : "No vehicle has reported a position yet."
        }
        style={styles.map}
      />
      <View style={styles.sheet}>
        <NativeError error={status.error} />
        <NativeError error={layers.error} />
        {status.data ? (
          <Text style={styles.line}>
            {pins.length} of {items.length} vehicles on the map. Tap a pin, then its label, to open
            the vehicle.
          </Text>
        ) : null}
        {offMap ? <Text style={styles.offMap}>{offMap}</Text> : null}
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
  line: {
    color: brand.navy,
    fontSize: 15,
    fontFamily: brandFonts.heading,
  },
  offMap: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 15,
    lineHeight: 21,
  },
});
