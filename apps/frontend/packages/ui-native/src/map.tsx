import { brand, brandFonts } from "@rada/design-tokens";
import { googleMapsKeyed } from "@rada/native-runtime";
import { useEffect, useMemo, useRef, useState } from "react";
import { Platform, type StyleProp, StyleSheet, Text, View, type ViewStyle } from "react-native";
import MapView, {
  Circle,
  type MapStyleElement,
  Marker,
  Polyline,
  PROVIDER_GOOGLE,
  type Region,
} from "react-native-maps";

import { fitRegion, type LatLon } from "./map-region";

export interface MapPin extends LatLon {
  key: string;
  color: string;
  title: string;
  description?: string;
  onPress?: () => void;
}

export interface MapZoneMark extends LatLon {
  key: string;
  name: string;
  radiusM: number;
  main: boolean;
}

export interface MapLine {
  points: readonly LatLon[];
  color: string;
}

const ZONE_STROKE = "rgba(3, 14, 84, 0.45)";
const ZONE_FILL = "rgba(3, 14, 84, 0.06)";
const CHECKPOINT = "rgba(3, 14, 84, 0.7)";
const ZONE_LABEL_MAX_DELTA = 0.08;

const CLEAN_MAP_STYLE: MapStyleElement[] = [
  { featureType: "poi", elementType: "labels", stylers: [{ visibility: "off" }] },
  { featureType: "poi.business", stylers: [{ visibility: "off" }] },
  { featureType: "transit", elementType: "labels.icon", stylers: [{ visibility: "off" }] },
];

const at = (point: LatLon) => ({ latitude: point.lat, longitude: point.lon });

/**
 * Google's map on both platforms, drawing only what Rada's server gives: the buses' last positions, the fleet's
 * zones and checkpoints, and a bus's own track. It calls no Directions, Geocoding or Roads service. With nothing
 * real to show it says so instead of centring on a guessed place.
 */
export function NativeMap({
  label,
  pins = [],
  zones = [],
  checkpoints = [],
  line,
  interactive = true,
  minSpan,
  focus,
  emptyText,
  style,
}: {
  label: string;
  pins?: readonly MapPin[];
  zones?: readonly MapZoneMark[];
  checkpoints?: readonly LatLon[];
  line?: MapLine;
  interactive?: boolean;
  minSpan?: number;
  focus?: LatLon | null;
  emptyText: string;
  style?: StyleProp<ViewStyle>;
}) {
  const region = useMemo(
    () =>
      focus
        ? fitRegion([focus], { minSpan: minSpan ?? 0.012 })
        : fitRegion(
            pins.length || line?.points.length
              ? [...pins, ...(line?.points ?? [])]
              : zones.filter((zone) => zone.main),
            minSpan === undefined ? {} : { minSpan },
          ),
    [focus, pins, line, zones, minSpan],
  );
  const mapRef = useRef<MapView | null>(null);
  const [regionDelta, setRegionDelta] = useState<number>(region?.latitudeDelta ?? 1);
  useEffect(() => {
    if (region) {
      setRegionDelta(region.latitudeDelta);
      mapRef.current?.animateToRegion(region, 250);
    }
  }, [region]);

  if (!region) {
    return (
      <View style={[styles.map, styles.empty, style]} accessibilityLabel={label}>
        <Text style={styles.emptyText}>{emptyText}</Text>
      </View>
    );
  }

  const googleMaps = googleMapsKeyed();
  const showZoneNames = interactive && regionDelta <= ZONE_LABEL_MAX_DELTA;
  const hasTargets = pins.length > 0 || (line?.points.length ?? 0) > 0 || Boolean(focus);

  return (
    <MapView
      key={!interactive && Platform.OS === "android" ? (hasTargets ? "targets" : "zones") : "map"}
      ref={mapRef}
      provider={googleMaps || Platform.OS === "android" ? PROVIDER_GOOGLE : undefined}
      customMapStyle={CLEAN_MAP_STYLE}
      style={[styles.map, style]}
      initialRegion={region}
      onRegionChangeComplete={(next: Region) => setRegionDelta(next.latitudeDelta)}
      accessibilityLabel={label}
      liteMode={!interactive && Platform.OS === "android"}
      scrollEnabled={interactive}
      zoomEnabled={interactive}
      rotateEnabled={false}
      pitchEnabled={false}
      toolbarEnabled={false}
      showsPointsOfInterests={false}
      showsBuildings={false}
      showsTraffic={false}
    >
      {zones.map((zone) => (
        <Circle
          key={zone.key}
          center={at(zone)}
          radius={zone.radiusM}
          strokeColor={ZONE_STROKE}
          fillColor={ZONE_FILL}
          strokeWidth={zone.main ? 1.5 : 1}
        />
      ))}
      {showZoneNames
        ? zones
            .filter((zone) => zone.main)
            .map((zone) => (
              <Marker
                key={`${zone.key}-name`}
                coordinate={at(zone)}
                anchor={{ x: 0.5, y: 0.5 }}
                tracksViewChanges={false}
                tappable={false}
              >
                <View style={styles.zonePill}>
                  <Text style={styles.zoneName}>{zone.name}</Text>
                </View>
              </Marker>
            ))
        : null}
      {checkpoints.map((checkpoint, index) => (
        <Circle
          key={`checkpoint-${index}`}
          center={at(checkpoint)}
          radius={25}
          strokeColor={CHECKPOINT}
          fillColor={CHECKPOINT}
        />
      ))}
      {line && line.points.length > 1 ? (
        <Polyline
          coordinates={line.points.map(at)}
          strokeColor={line.color}
          strokeWidth={5}
          lineCap="round"
          lineJoin="round"
        />
      ) : null}
      {pins.map((pin) => (
        <Marker
          key={pin.key}
          coordinate={at(pin)}
          pinColor={pin.color}
          title={pin.title}
          {...(pin.description ? { description: pin.description } : {})}
          {...(pin.onPress ? { onCalloutPress: pin.onPress } : {})}
        />
      ))}
    </MapView>
  );
}

const styles = StyleSheet.create({
  map: {
    width: "100%",
    minHeight: 200,
    borderRadius: 16,
    overflow: "hidden",
  },
  empty: {
    alignItems: "center",
    justifyContent: "center",
    padding: 20,
    backgroundColor: brand.cream,
  },
  emptyText: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 15,
    textAlign: "center",
  },
  zonePill: {
    backgroundColor: "rgba(255, 255, 255, 0.9)",
    borderColor: "rgba(3, 14, 84, 0.16)",
    borderWidth: 1,
    borderRadius: 6,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  zoneName: {
    color: brand.navy,
    fontSize: 11,
    fontFamily: brandFonts.heading,
  },
});
