import { brand } from "@rada/design-tokens";
import { formatDate, formatTime } from "@rada/format";
import {
  installedVersion,
  type RestartOutcome,
  runningBundle,
  runningUpdateText,
  useAppUpdate,
} from "@rada/native-runtime";
import { useCallback, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { NativeButton, NativeCard } from "./controls";

const NOT_RESTARTED: Partial<Record<RestartOutcome, string>> = {
  held: "Finish what you are doing first. The update will be waiting.",
  failed: "That did not restart. Close the app and open it again to use the update.",
};

/** Shown only while an update is on the phone and waiting. `canWait` adds a way to put it aside until the next start. */
export function NativeUpdateNotice({ canWait = false }: { canWait?: boolean }) {
  const { ready, restart } = useAppUpdate();
  const [waiting, setWaiting] = useState(false);
  const [outcome, setOutcome] = useState<RestartOutcome | null>(null);
  const restartNow = useCallback(() => {
    setOutcome("restarting");
    void restart().then(setOutcome);
  }, [restart]);
  const later = useCallback(() => setWaiting(true), []);
  const problem = outcome ? NOT_RESTARTED[outcome] : undefined;

  return ready && !waiting ? (
    <NativeCard>
      <View accessibilityLiveRegion="polite" style={styles.body}>
        <Text style={styles.title}>An update is ready</Text>
        <Text style={styles.detail}>
          Rada will close and open again. It takes a few seconds, then you unlock it as usual.
        </Text>
        {problem ? (
          <Text accessibilityRole="alert" style={styles.detail}>
            {problem}
          </Text>
        ) : null}
      </View>
      <NativeButton
        label={outcome === "restarting" ? "Restarting…" : "Restart now"}
        disabled={outcome === "restarting"}
        onPress={restartNow}
      />
      {canWait ? (
        <Pressable accessibilityRole="button" onPress={later} style={styles.later}>
          <Text style={styles.laterText}>Later</Text>
        </Pressable>
      ) : null}
    </NativeCard>
  ) : null;
}

/** What a person reads out to support: the store version, and the update running on top of it. */
export function NativeAppVersion() {
  const version = installedVersion();
  const update = runningUpdateText(
    runningBundle(),
    (at) => `${formatDate(at.toISOString())}, ${formatTime(at.toISOString())}`,
  );

  return version ? (
    <View>
      <Text selectable style={styles.version}>
        App version {version}
      </Text>
      {update ? (
        <Text selectable style={styles.version}>
          {update}
        </Text>
      ) : null}
    </View>
  ) : null;
}

const styles = StyleSheet.create({
  body: { gap: 4 },
  title: { color: brand.navy, fontSize: 16, fontWeight: "700" },
  detail: { color: brand.muted, fontSize: 13, lineHeight: 18 },
  later: { minHeight: 44, alignItems: "center", justifyContent: "center" },
  laterText: { color: brand.navy, fontSize: 14, fontWeight: "700" },
  version: { color: brand.muted, fontSize: 13, lineHeight: 19, textAlign: "center" },
});
