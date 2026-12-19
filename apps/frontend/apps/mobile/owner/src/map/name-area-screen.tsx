import { ApiError } from "@rada/api-client";
import { brand } from "@rada/design-tokens";
import { createZoneEditor } from "@rada/fleet";
import { restartHolds, useRestartHold } from "@rada/native-runtime";
import { currentPhoneFix } from "@rada/native-runtime/location";
import { NativeError } from "@rada/ui-native";
import { NativeMap } from "@rada/ui-native/map";
import { useNavigation } from "@react-navigation/native";
import { useCallback, useMemo, useRef, useState } from "react";
import {
  KeyboardAvoidingView,
  Linking,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { LinkButton, PrimaryButton } from "../auth/ui";
import { useOwnerSession } from "../context";
import {
  type Area,
  DEFAULT_RADIUS_M,
  mapSpan,
  placeAt,
  type Point,
  RADIUS_CHOICES_M,
  roughFixLine,
  stretchArea,
  stretchProblem,
  touchedLine,
} from "./area";
import { AreaStart } from "./area-start";
import { useOperationQuery, useTrackingServices } from "./data";
import { namedPlaces, zoneMarks } from "./layers";
import { type Choice, Choices, NameField, PinSheet } from "./name-area-parts";
import {
  fixProblem,
  type KnownPlaceChoice,
  knownPlaceLine,
  planPlace,
  savePlace,
} from "./name-place";
import { Flag, look, Note } from "./parts";

type Mode = "spot" | "stretch";

interface Spot extends Point {
  accuracyM: number | null;
}

const FIX = { goodEnoughM: 25, waitMs: 12_000 };
const MODES: readonly Choice<Mode>[] = [
  { label: "One spot", value: "spot" },
  { label: "Start to end", value: "stretch" },
];
const RADII = RADIUS_CHOICES_M.map((value) => ({ label: `${value} m`, value }));
const OVERNIGHT: readonly Choice<boolean | null>[] = [
  { label: "Yes", value: true },
  { label: "No", value: false },
  { label: "Not sure", value: null },
];
const KNOWN_CHOICES: readonly Choice<KnownPlaceChoice>[] = [
  { label: "Change its name", value: "rename" },
  { label: "Add another name", value: "also" },
  { label: "It's a different place", value: "new" },
];
const NAME_LABELS: Record<KnownPlaceChoice, string> = {
  rename: "New name",
  also: "Another name people use",
  new: "Name of this place",
};

const starts = new AreaStart();
restartHolds.take(() => starts.waiting(Date.now()));

function guidance(mode: Mode, start: Spot | null, pin: Spot | null, movingStart: boolean): string {
  if (movingStart) {
    return "Now tap the map where the start should be.";
  }
  if (mode === "spot") {
    return pin
      ? "To move the pin, tap the map where it should be, or hold it and drag it."
      : "Stand at the place and tap Use where I am, or tap the map.";
  }
  if (!start) {
    return "Go to where it begins and tap Start here, or tap the map.";
  }

  return pin
    ? "Tapping the map moves the end. To move the start, tap it, then tap the map."
    : "The start is set, and is kept for two hours. Go to where it ends and tap End here, or tap the map. To move the start, tap it, then tap the map.";
}

/** Names an area from where the owner stands, as one spot or from a start to an end, or puts right the names of a
 *  place already on the map. */
export function NameAreaScreen() {
  const session = useOwnerSession();
  const navigation = useNavigation();
  const services = useTrackingServices();
  useRestartHold();
  const layers = useOperationQuery(
    "liveLayers",
    useCallback((signal: AbortSignal) => services.live.layers(signal), [services]),
  );
  const scope = `${session.actor?.user_id}:${session.actor?.tenant_id}`;
  const [start, setStart] = useState<Spot | null>(() => {
    const kept = starts.read(scope, Date.now());

    return kept && { ...kept, accuracyM: null };
  });
  const [mode, setMode] = useState<Mode>(start ? "stretch" : "spot");
  const [pin, setPin] = useState<Spot | null>(null);
  const [movingStart, setMovingStart] = useState(false);
  const [radiusM, setRadiusM] = useState<number>(DEFAULT_RADIUS_M);
  const [name, setName] = useState("");
  const [overnight, setOvernight] = useState<boolean | null>();
  const [chosen, setChosen] = useState<{ placeId: string; choice: KnownPlaceChoice } | null>(null);
  const [finding, setFinding] = useState(false);
  const [findError, setFindError] = useState<unknown>(null);
  const [asking, setAsking] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [viewKey, setViewKey] = useState(0);
  const search = useRef(0);

  const places = useMemo(() => namedPlaces(layers.data), [layers.data]);
  const stretch = mode === "stretch";
  const apart = stretch && start && pin ? stretchProblem(start, pin) : null;
  const area = useMemo((): Area | null => {
    if (!pin) {
      return null;
    }
    if (mode === "spot") {
      return { lat: pin.lat, lon: pin.lon, radiusM };
    }

    return start ? stretchArea(start, pin) : null;
  }, [mode, start, pin, radiusM]);
  const known = !stretch && pin ? placeAt(pin, places) : null;
  const choice = known && chosen?.placeId === known.id ? chosen.choice : null;
  const naming = !known || choice === "new";
  const plan = planPlace({
    name,
    area: apart ? null : area,
    overnight,
    known,
    choice,
    places,
  });
  const focus = pin ?? (stretch ? start : null);
  const roughness = Math.max(pin?.accuracyM ?? 0, (stretch && start?.accuracyM) || 0);
  const rough = focus ? roughFixLine(roughness || null, area?.radiusM ?? radiusM) : null;
  const touched = naming && area && !apart ? touchedLine(area, places) : null;
  const zones = useMemo(
    () => [
      ...zoneMarks(layers.data),
      ...(area && naming && !saved
        ? [{ ...area, key: "new-area", name: name.trim() || "New place", main: overnight !== true }]
        : []),
    ],
    [layers.data, area, naming, saved, name, overnight],
  );
  const stopFinding = useCallback(() => {
    search.current += 1;
    setFinding(false);
    setFindError(null);
  }, []);
  const keepStart = useCallback(
    (spot: Spot) => {
      starts.keep(scope, { lat: spot.lat, lon: spot.lon }, Date.now());
      setStart(spot);
    },
    [scope],
  );
  const dragged = useCallback(
    (end: "start" | "pin", point: Point) => {
      stopFinding();
      setSaveError(null);
      const spot = { ...point, accuracyM: null };
      if (end === "start") {
        keepStart(spot);
      } else {
        setPin(spot);
      }
    },
    [stopFinding, keepStart],
  );
  const movable = !saving && !saved;
  const pins = useMemo(() => {
    const drag = (end: "start" | "pin") =>
      movable ? { onMove: (point: Point) => dragged(end, point) } : {};

    return [
      ...(stretch && start
        ? [
            {
              key: "start",
              color: brand.navy,
              title: "Start",
              lat: start.lat,
              lon: start.lon,
              ...drag("start"),
              ...(movable ? { onPress: () => setMovingStart(true) } : {}),
            },
          ]
        : []),
      ...(pin
        ? [
            {
              key: "pin",
              color: brand.orange,
              title: stretch ? "End" : "Here",
              lat: pin.lat,
              lon: pin.lon,
              ...drag("pin"),
            },
          ]
        : []),
    ];
  }, [stretch, start, pin, movable, dragged]);

  const put = (spot: Spot) => {
    setSaveError(null);
    if (stretch && !start) {
      keepStart(spot);
    } else {
      setPin(spot);
    }
  };
  const findMe = async () => {
    stopFinding();
    const mine = search.current;
    setFinding(true);
    try {
      const fix = await currentPhoneFix(FIX);
      if (mine === search.current) {
        put({ lat: fix.lat, lon: fix.lon, accuracyM: fix.accuracy_m });
        setViewKey((key) => key + 1);
      }
    } catch (error) {
      if (mine === search.current) {
        setFindError(fixProblem(error));
      }
    } finally {
      if (mine === search.current) {
        setFinding(false);
      }
    }
  };
  const tapped = (point: Point) => {
    if (saving || saved) {
      return;
    }
    stopFinding();
    if (movingStart && start) {
      setMovingStart(false);
      dragged("start", point);

      return;
    }
    put({ ...point, accuracyM: null });
  };
  const changeMode = (next: Mode) => {
    stopFinding();
    setMovingStart(false);
    setMode(next);
    setPin(null);
  };
  const startAgain = () => {
    stopFinding();
    setMovingStart(false);
    starts.forget();
    setStart(null);
    setPin(null);
  };
  const choose = (next: KnownPlaceChoice) => {
    if (known) {
      setChosen({ placeId: known.id, choice: next });
      setName(next === "rename" ? known.name : "");
      setSaveError(null);
    }
  };
  const save = async () => {
    if (!plan.change || saving) {
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      setSaved(await savePlace(session, createZoneEditor(session.http), plan.change));
      starts.forget();
      layers.reload();
    } catch (error) {
      setSaveError(error);
    } finally {
      setSaving(false);
    }
  };
  const nameAnother = () => {
    startAgain();
    setName("");
    setOvernight(undefined);
    setChosen(null);
    setSaved(null);
    setMode("spot");
  };
  const toChangePin = () => {
    setAsking(false);
    navigation.navigate("ChangePin");
  };
  const findLabel = !stretch ? "Use where I am" : start ? "End here" : "Start here";

  return (
    <KeyboardAvoidingView
      style={styles.screen}
      behavior={Platform.OS === "ios" ? "padding" : "height"}
    >
      <NativeMap
        label="Map for naming a place"
        pins={pins}
        zones={zones}
        focus={focus}
        minSpan={mapSpan(area)}
        viewKey={viewKey}
        onPress={tapped}
        emptyText={layers.loading ? "Loading the map…" : `Tap ${findLabel} to begin.`}
        style={styles.map}
      />
      <ScrollView
        style={styles.sheet}
        contentContainerStyle={styles.form}
        keyboardShouldPersistTaps="handled"
      >
        {saved ? (
          <>
            <Text style={look.text} accessibilityLiveRegion="polite">
              {saved}
            </Text>
            <PrimaryButton label="Done" onPress={() => navigation.goBack()} />
            <LinkButton label="Name another place" onPress={nameAnother} />
          </>
        ) : (
          <>
            <Choices
              label="What are you naming?"
              options={MODES}
              value={mode}
              onChange={changeMode}
            />
            <Note>{guidance(mode, start, pin, movingStart)}</Note>
            <View style={styles.actions}>
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ disabled: finding }}
                disabled={finding}
                onPress={() => void findMe()}
                style={look.button}
              >
                <Text style={look.buttonText}>{finding ? "Finding you…" : findLabel}</Text>
              </Pressable>
              {stretch && start ? (
                <Pressable accessibilityRole="button" onPress={startAgain} style={styles.quiet}>
                  <Text style={look.buttonText}>Start again</Text>
                </Pressable>
              ) : null}
            </View>
            <NativeError error={findError} />
            {findError instanceof ApiError && findError.code === "location_permission_required" ? (
              <LinkButton label="Open phone settings" onPress={() => void Linking.openSettings()} />
            ) : null}
            <NativeError error={layers.error} />
            {rough ? <Flag tone="warn">{rough}</Flag> : null}
            {apart ? <Flag tone="bad">{apart}</Flag> : null}
            {known ? (
              <>
                <Text style={look.text}>{knownPlaceLine(known)}</Text>
                <Choices
                  label="What do you want to do?"
                  options={KNOWN_CHOICES}
                  value={choice ?? undefined}
                  onChange={choose}
                />
              </>
            ) : null}
            {area && (!known || choice) ? (
              <>
                <NameField label={NAME_LABELS[choice ?? "new"]} value={name} onChange={setName} />
                {naming ? (
                  <>
                    {stretch ? null : (
                      <Choices
                        label="How far does it reach from the pin?"
                        options={RADII}
                        value={radiusM}
                        onChange={setRadiusM}
                      />
                    )}
                    <Choices
                      label="Do vehicles sleep here at night?"
                      options={OVERNIGHT}
                      value={overnight}
                      onChange={setOvernight}
                    />
                    <Note>If they do, trips will not start or end here.</Note>
                  </>
                ) : null}
                {touched ? <Flag tone="warn">{touched}</Flag> : null}
                {plan.note ? <Flag tone="warn">{plan.note}</Flag> : null}
                {plan.problem ? <Flag tone="bad">{plan.problem}</Flag> : null}
                <NativeError error={saveError} />
                <PrimaryButton
                  label={saving ? "Saving…" : "Save"}
                  disabled={!plan.change || saving}
                  onPress={() => (session.demo ? void save() : setAsking(true))}
                />
              </>
            ) : null}
          </>
        )}
      </ScrollView>
      <PinSheet
        session={session}
        visible={asking}
        onChecked={() => {
          setAsking(false);
          void save();
        }}
        onDismiss={() => setAsking(false)}
        onNoPin={toChangePin}
      />
    </KeyboardAvoidingView>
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
    maxHeight: "60%",
    borderTopLeftRadius: 22,
    borderTopRightRadius: 22,
    backgroundColor: brand.paper,
  },
  form: {
    gap: 10,
    padding: 16,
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
