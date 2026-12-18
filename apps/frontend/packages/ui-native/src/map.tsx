import { brand, brandFonts } from "@rada/design-tokens";
import { googleMapsKeyed } from "@rada/native-runtime";
import { useEffect, useMemo, useRef, useState } from "react";
import { Platform, type StyleProp, StyleSheet, Text, View, type ViewStyle } from "react-native";
import MapView, {
  Circle,
  type Details,
  type MapPressEvent,
  type MapStyleElement,
  Marker,
  type MarkerDragStartEndEvent,
  Polyline,
  PROVIDER_GOOGLE,
  type Region,
} from "react-native-maps";
import Svg, { Path, Rect } from "react-native-svg";

import { between, fitRegion, glides, type LatLon, type MapRegion } from "./map-region";

export type BusLook = "bus" | "arrow" | "dot";

export interface BusMark {
  plate: string;
  /** Which way its front points, in degrees clockwise from north; null when that is not known. */
  heading: number | null;
  /** Drawn as a bus seen from above, a navigation arrow or a dot. */
  look: BusLook;
  /** The colour of its status, kept on its plate whatever colour the mark itself was given. */
  status: string;
}

export interface MapPin extends LatLon {
  key: string;
  color: string;
  title: string;
  description?: string;
  /** Draws the bus's own mark, turned the way it faces, with its number plate under it, instead of a plain pin. */
  bus?: BusMark;
  onPress?: () => void;
  /** Lets the person hold the pin and drag it; called with where they let it go. */
  onMove?: (point: LatLon) => void;
  glideMs?: number;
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
const DEGREE_M = 111_320;

// Google writes its own names over the map, and on a fleet map every one of them is in the way: at the span a
// whole fleet needs, station, landmark and estate names pile on top of each other and on top of Rada's markers.
// Only the geometry and the town names earn their place, so the labels that are not those come off. The preview
// card is wider still and is read at a glance, so it loses road names too.
const QUIET_LABELS: MapStyleElement[] = [
  { featureType: "poi", elementType: "labels", stylers: [{ visibility: "off" }] },
  { featureType: "poi.business", stylers: [{ visibility: "off" }] },
  { featureType: "transit", stylers: [{ visibility: "off" }] },
  { featureType: "landscape.man_made", elementType: "labels", stylers: [{ visibility: "off" }] },
  { featureType: "administrative.land_parcel", stylers: [{ visibility: "off" }] },
  {
    featureType: "administrative.neighborhood",
    elementType: "labels",
    stylers: [{ visibility: "off" }],
  },
  { featureType: "water", elementType: "labels", stylers: [{ visibility: "off" }] },
];
const CLEAN_MAP_STYLE: MapStyleElement[] = [
  ...QUIET_LABELS,
  { featureType: "road", elementType: "labels.icon", stylers: [{ visibility: "off" }] },
];
const PREVIEW_MAP_STYLE: MapStyleElement[] = [
  ...QUIET_LABELS,
  { featureType: "road", elementType: "labels", stylers: [{ visibility: "off" }] },
];

const at = (point: LatLon) => ({ latitude: point.lat, longitude: point.lon });

/** Whether two regions show the same thing: a move or a zoom under a twentieth of the span is not worth an animation. */
function sameView(was: MapRegion | null, next: MapRegion): boolean {
  if (!was) {
    return false;
  }
  const slack = Math.max(next.latitudeDelta, next.longitudeDelta) / 20;

  return (
    Math.abs(was.latitude - next.latitude) < slack &&
    Math.abs(was.longitude - next.longitude) < slack &&
    Math.abs(was.latitudeDelta - next.latitudeDelta) < slack &&
    Math.abs(was.longitudeDelta - next.longitudeDelta) < slack
  );
}

const GLIDE_STEP_MS = 100;

/** Where a pin is drawn: at its position, or on the way there when it glides, so a followed bus drives along. */
function useGlide({ lat, lon, glideMs }: MapPin): LatLon {
  const [drawn, setDrawn] = useState<LatLon>({ lat, lon });
  const last = useRef<LatLon>({ lat, lon });
  useEffect(() => {
    if (!glideMs) {
      return undefined;
    }
    const from = last.current;
    const to = { lat, lon };
    const took = glides(from, to) ? glideMs : 0;
    const began = Date.now();
    const timer = setInterval(() => {
      const share = took ? (Date.now() - began) / took : 1;
      last.current = between(from, to, share);
      setDrawn(last.current);
      if (share >= 1) {
        clearInterval(timer);
      }
    }, GLIDE_STEP_MS);

    return () => clearInterval(timer);
  }, [lat, lon, glideMs]);

  return glideMs ? drawn : { lat, lon };
}

const BUS_BOX = 48;
const PLATE_HEIGHT = 20;
const BUS_ANCHOR = { x: 0.5, y: BUS_BOX / 2 / (BUS_BOX + PLATE_HEIGHT) };
const BUS_CENTRE = { x: 0, y: PLATE_HEIGHT / 2 };
const REDRAW_MS = 600;

/** The map keeps a marker as a picture: it is redrawn only while its look is new, so a moving bus stays cheap. */
function useRedraw(look: string | null): boolean {
  const [drawn, setDrawn] = useState<string | null>(null);
  useEffect(() => {
    if (look === null) {
      return undefined;
    }
    const timer = setTimeout(() => setDrawn(look), REDRAW_MS);

    return () => clearTimeout(timer);
  }, [look]);

  return drawn !== look;
}

const HALO = "rgba(0, 0, 0, 0.22)";
const EDGE = "#ffffff";
const GLASS = "#1f2a44";
const BUS_BODY = "M20 3h8a5 5 0 0 1 5 5v32a5 5 0 0 1-5 5h-8a5 5 0 0 1-5-5V8a5 5 0 0 1 5-5z";
const ROOF_PANELS = [17.5, 27];
const ARROW = "M24 5L37 40L24 32.5L11 40z";
const DOT = "M15 24a9 9 0 1 0 18 0a9 9 0 1 0-18 0z";
const POINTER = "M24 6.5l5 6.5h-10z";

/** A shape with a white edge over a soft shadow, the way Google draws its own vehicles, so it stands out on any map. */
function Raised({ d, color }: { d: string; color: string }) {
  return (
    <>
      <Path d={d} fill={HALO} stroke={HALO} strokeWidth={5} strokeLinejoin="round" />
      <Path d={d} fill={color} stroke={EDGE} strokeWidth={2.2} strokeLinejoin="round" />
    </>
  );
}

function BusShape({ color, front }: { color: string; front: boolean }) {
  return (
    <>
      {front ? <Path d="M12.6 10.5h2.6v4h-2.6zM32.8 10.5h2.6v4h-2.6z" fill={GLASS} /> : null}
      <Raised d={BUS_BODY} color={color} />
      {ROOF_PANELS.map((y) => (
        <Rect key={y} x={18.5} y={y} width={11} height={7.5} rx={1.6} fill={EDGE} opacity={0.28} />
      ))}
      {front ? (
        <>
          <Path d="M17.6 9.4q6.4-2.6 12.8 0l-1.1 4.6H18.7z" fill={GLASS} opacity={0.88} />
          <Path d="M19 40.2h10l-.7 2.3h-8.6z" fill={GLASS} opacity={0.55} />
        </>
      ) : null}
    </>
  );
}

/** The mark drawn with its front up. What shows the front (windscreen, arrow tip, pointer) is drawn only when the way
 *  the bus faces is known; an arrow with no known direction would point the wrong way, so it falls back to a dot. */
function MarkShape({ look, color, front }: { look: BusLook; color: string; front: boolean }) {
  if (look === "bus") {
    return <BusShape color={color} front={front} />;
  }
  if (look === "arrow" && front) {
    return <Raised d={ARROW} color={color} />;
  }

  return (
    <>
      {front ? (
        <Path d={POINTER} fill={color} stroke={EDGE} strokeWidth={1.5} strokeLinejoin="round" />
      ) : null}
      <Raised d={DOT} color={color} />
    </>
  );
}

function BusFromAbove({ color, bus }: { color: string; bus: BusMark }) {
  return (
    <View style={{ transform: [{ rotate: `${bus.heading ?? 0}deg` }] }}>
      <Svg width={BUS_BOX} height={BUS_BOX} viewBox="0 0 48 48">
        <MarkShape look={bus.look} color={color} front={bus.heading !== null} />
      </Svg>
    </View>
  );
}

function BusBadge({ color, bus }: { color: string; bus: BusMark }) {
  return (
    <View style={styles.bus} collapsable={false}>
      <BusFromAbove color={color} bus={bus} />
      <View style={styles.busPlate}>
        <View style={[styles.busStatus, { backgroundColor: bus.status }]} />
        <Text style={styles.busPlateText} numberOfLines={1} allowFontScaling={false}>
          {bus.plate}
        </Text>
      </View>
    </View>
  );
}

function PinMarker({ pin }: { pin: MapPin }) {
  const { bus, color, onMove } = pin;
  const redraw = useRedraw(
    bus ? `${color} ${bus.plate} ${bus.heading} ${bus.look} ${bus.status}` : null,
  );

  return (
    <Marker
      coordinate={at(useGlide(pin))}
      title={pin.title}
      {...(bus
        ? { anchor: BUS_ANCHOR, centerOffset: BUS_CENTRE, tracksViewChanges: redraw }
        : { pinColor: color })}
      {...(pin.description ? { description: pin.description } : {})}
      {...(pin.onPress ? { onPress: pin.onPress } : {})}
      {...(onMove
        ? {
            draggable: true,
            onDragEnd: ({ nativeEvent: { coordinate } }: MarkerDragStartEndEvent) =>
              onMove({ lat: coordinate.latitude, lon: coordinate.longitude }),
          }
        : {})}
    >
      {bus ? <BusBadge color={color} bus={bus} /> : null}
    </Marker>
  );
}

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
  traffic = false,
  viewKey = 0,
  onMovedByHand,
  onPress,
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
  traffic?: boolean;
  /** Change it to take the view back after the person has moved the map. */
  viewKey?: number;
  onMovedByHand?: () => void;
  onPress?: (point: LatLon) => void;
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
  const shown = useRef<MapRegion | null>(null);
  const movedByHand = useRef(false);
  const [regionDelta, setRegionDelta] = useState<number>(region?.latitudeDelta ?? 1);
  useEffect(() => {
    movedByHand.current = false;
    shown.current = null;
  }, [viewKey]);
  useEffect(() => {
    // Every refresh builds a new region object even when the buses have barely moved, and animating to it redraws
    // the map and its labels each time. Only a move worth seeing is followed, so a map that is already right stays
    // still instead of swimming on every poll. Once the person pans or zooms, the view is theirs: the pins keep
    // moving, but the map no longer jumps back to fit them.
    if (region && !movedByHand.current && !sameView(shown.current, region)) {
      shown.current = region;
      setRegionDelta(region.latitudeDelta);
      mapRef.current?.animateToRegion(region, 250);
    }
  }, [region, viewKey]);

  if (!region) {
    return (
      <View style={[styles.map, styles.empty, style]} accessibilityLabel={label}>
        <Text style={styles.emptyText}>{emptyText}</Text>
      </View>
    );
  }

  const googleMaps = googleMapsKeyed();
  const showZoneNames = interactive && regionDelta <= ZONE_LABEL_MAX_DELTA;
  // A fleet can have a couple of hundred zones. Drawn at the span a whole fleet needs, most are a smudge a pixel
  // or two across, so they cost a shape each and give the eye nothing: only a circle wide enough to be read as a
  // circle is worth drawing, and only one that is drawn is worth naming.
  const inView = zones.filter((zone) => (2 * zone.radiusM) / DEGREE_M >= regionDelta / 50);
  const hasTargets = pins.length > 0 || (line?.points.length ?? 0) > 0 || Boolean(focus);

  return (
    <MapView
      key={!interactive && Platform.OS === "android" ? (hasTargets ? "targets" : "zones") : "map"}
      ref={mapRef}
      provider={googleMaps || Platform.OS === "android" ? PROVIDER_GOOGLE : undefined}
      customMapStyle={interactive ? CLEAN_MAP_STYLE : PREVIEW_MAP_STYLE}
      style={[styles.map, style]}
      initialRegion={region}
      onRegionChangeComplete={(next: Region, details?: Details) => {
        // Google's map says which moves were the person's; Apple's does not, so there it keeps following.
        if (details?.isGesture) {
          movedByHand.current = true;
          onMovedByHand?.();
        }
        setRegionDelta(next.latitudeDelta);
      }}
      {...(onPress
        ? {
            onPress: ({ nativeEvent: { coordinate } }: MapPressEvent) =>
              onPress({ lat: coordinate.latitude, lon: coordinate.longitude }),
          }
        : {})}
      accessibilityLabel={label}
      liteMode={!interactive && Platform.OS === "android"}
      scrollEnabled={interactive}
      zoomEnabled={interactive}
      rotateEnabled={false}
      pitchEnabled={false}
      toolbarEnabled={false}
      showsPointsOfInterests={false}
      showsBuildings={false}
      showsTraffic={traffic}
    >
      {inView.map((zone) => (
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
        ? inView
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
        <PinMarker key={pin.key} pin={pin} />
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
  bus: {
    width: 96,
    height: BUS_BOX + PLATE_HEIGHT,
    alignItems: "center",
  },
  busPlate: {
    height: PLATE_HEIGHT,
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 7,
    borderRadius: PLATE_HEIGHT / 2,
    backgroundColor: brand.navy,
  },
  busStatus: {
    width: 8,
    height: 8,
    borderRadius: 4,
    borderWidth: 1,
    borderColor: brand.paper,
  },
  busPlateText: {
    color: brand.paper,
    fontFamily: brandFonts.heading,
    fontSize: 11,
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
