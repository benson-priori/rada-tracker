import { brand, brandFonts } from "@rada/design-tokens";
import { offMapLine, splitByMap } from "@rada/fleet";
import { NativeError } from "@rada/ui-native";
import { NativeMap } from "@rada/ui-native/map";
import { useNavigation } from "@react-navigation/native";
import { ArrowLeft } from "lucide-react-native";
import { useCallback, useMemo } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useBusStyles } from "./bus-style-store";
import { useOperationQuery, useTrackingServices } from "./data";
import { checkpoints, vehiclePins, zoneMarks } from "./layers";
import { useOpen } from "./open";
import { look } from "./parts";
import { WATCHED_MAP_REFRESH_MS } from "./refresh";
import { followTarget } from "./routes";
import { useNamePlace } from "./use-name-place";

/** The whole fleet on one map, with every vehicle that has no reported position named below it. */
export function FullMapScreen() {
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
  const nameHere = useNamePlace(layers.reload);
  const { styles: busStyles } = useBusStyles();
  const items = useMemo(() => status.data?.items ?? [], [status.data]);
  const pins = useMemo(
    () =>
      vehiclePins(items, { open: (vehicleId) => open(followTarget(vehicleId)), styles: busStyles }),
    [items, open, busStyles],
  );
  const zones = useMemo(() => zoneMarks(layers.data), [layers.data]);
  const marks = useMemo(() => checkpoints(layers.data), [layers.data]);
  const offMap = offMapLine(splitByMap(items).offMap);

  return (
    <View style={styles.screen}>
      <NativeMap
        label="Map of your fleet"
        pins={pins}
        zones={zones}
        checkpoints={marks}
        emptyText={
          status.loading
            ? "Loading the map…"
            : status.missing
              ? "The live map is not available yet."
              : "No vehicle has reported a position yet."
        }
        style={styles.map}
      />
      <BackToHome />
      <View style={styles.sheet}>
        <NativeError error={status.error} />
        <NativeError error={layers.error} />
        {status.data ? (
          <Text style={styles.line}>
            {pins.length} of {items.length} vehicles on the map. Tap one to track it live.
          </Text>
        ) : null}
        {offMap ? <Text style={styles.offMap}>{offMap}</Text> : null}
        {nameHere ? (
          <Pressable accessibilityRole="button" onPress={nameHere} style={look.button}>
            <Text style={look.buttonText}>Name this place</Text>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

/** The map hides the header to fill the screen, so it draws its own way back, clear of the notch. */
function BackToHome() {
  const navigation = useNavigation();
  const insets = useSafeAreaInsets();

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Back"
      hitSlop={8}
      onPress={() => navigation.goBack()}
      style={[styles.back, { top: insets.top + 8, left: insets.left + 12 }]}
    >
      <ArrowLeft color={brand.navy} size={22} strokeWidth={2.4} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  back: {
    position: "absolute",
    width: 44,
    height: 44,
    borderRadius: 22,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: brand.paper,
    shadowColor: "#000000",
    shadowOpacity: 0.22,
    shadowRadius: 6,
    shadowOffset: { width: 0, height: 2 },
    elevation: 4,
  },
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
