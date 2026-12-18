import { isEasyPin } from "@rada/contracts";
import { brand, brandFonts } from "@rada/design-tokens";
import { NativeToggle } from "@rada/ui-native";
import { useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { glance } from "./biometric";
import {
  GLANCE_WORDS,
  type GlanceKind,
  NEW_PIN_PROBLEMS,
  newPinProblem,
  PIN_LENGTH,
  pressPinKey,
} from "./rules";
import { Body, Heading, PinPad, Problem } from "./ui";

/** A new PIN entered twice. Easy PINs and a mismatch start the second entry again with the reason shown. */
export function NewPin({
  title,
  busy,
  onChosen,
}: {
  title: string;
  busy: boolean;
  onChosen: (pin: string, enableBiometric?: boolean) => void;
}) {
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [bioKind, setBioKind] = useState<GlanceKind | null>(null);
  const [useBio, setUseBio] = useState(true);
  useEffect(() => {
    let live = true;
    void Promise.all([glance.available(), glance.kind()]).then(([available, kind]) => {
      if (live && available) {
        setBioKind(kind);
      }
    });

    return () => {
      live = false;
    };
  }, []);
  const onKey = (key: string) => {
    if (key === "glance") {
      return;
    }
    if (!confirming) {
      const next = pressPinKey(first, key);
      setFirst(next);
      if (next.length === PIN_LENGTH) {
        const reason = newPinProblem(next, next, isEasyPin);
        if (reason) {
          setProblem(NEW_PIN_PROBLEMS[reason]);
          setFirst("");
        } else {
          setProblem(null);
          setConfirming(true);
        }
      }

      return;
    }
    const next = pressPinKey(second, key);
    setSecond(next);
    if (next.length === PIN_LENGTH) {
      const reason = newPinProblem(first, next, isEasyPin);
      if (reason) {
        setProblem(NEW_PIN_PROBLEMS[reason]);
        setFirst("");
        setSecond("");
        setConfirming(false);
      } else {
        onChosen(next, bioKind !== null && useBio);
      }
    }
  };

  return (
    <>
      <Heading>{confirming ? "Enter it again" : title}</Heading>
      <Body>
        {confirming
          ? "Enter the same four digits to confirm."
          : "Four digits. Avoid repeats like 0000, runs like 1234 and years."}
      </Body>
      <PinPad value={confirming ? second : first} onKey={onKey} glance={null} disabled={busy} />
      {bioKind ? (
        <View style={styles.bioRow}>
          <Text style={styles.bioText}>Also unlock with {GLANCE_WORDS[bioKind].name}</Text>
          <NativeToggle
            accessibilityLabel={`Also unlock with ${GLANCE_WORDS[bioKind].name}`}
            value={useBio}
            disabled={busy}
            onValueChange={setUseBio}
          />
        </View>
      ) : null}
      <Problem error={problem} />
    </>
  );
}

const styles = StyleSheet.create({
  bioRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
    paddingVertical: 4,
  },
  bioText: {
    flex: 1,
    color: brand.navy,
    fontFamily: brandFonts.text,
    fontSize: 15,
  },
});
