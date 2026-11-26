import { ALERT_SWITCHES, type AlertSwitch, createAlertPreferences, withSwitch } from "@rada/alerts";
import type { AlertPreferencesOut } from "@rada/contracts";
import { brand } from "@rada/design-tokens";
import { useNativeMutation } from "@rada/native-runtime";
import { NativeCard, NativeError, NativeSectionHeader, NativeToggle } from "@rada/ui-native";
import { useCallback, useEffect, useMemo, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { useOwnerSession } from "../context";
import { useOperationQuery } from "../map/data";
import { Note } from "../map/parts";

/** The owner's alert switches. Each change saves the whole set; a save that fails puts the switch back. */
export function AlertsSection() {
  const { http } = useOwnerSession();
  const store = useMemo(() => createAlertPreferences(http), [http]);
  const loaded = useOperationQuery(
    "alertPreferences",
    useCallback((signal: AbortSignal) => store.get(signal), [store]),
  );
  const [shown, setShown] = useState<AlertPreferencesOut | null>(null);
  useEffect(() => {
    if (loaded.data) {
      setShown(loaded.data);
    }
  }, [loaded.data]);
  const save = useNativeMutation(
    useCallback((next: AlertPreferencesOut) => store.set(next), [store]),
  );
  const change = async (key: AlertSwitch, on: boolean) => {
    if (!shown) {
      return;
    }
    const before = shown;
    const next = withSwitch(shown, key, on);
    setShown(next);
    const result = await save.run(next);
    setShown(result.ok ? result.value : before);
  };

  return (
    <View style={styles.section}>
      <NativeSectionHeader title="Alerts" />
      <NativeCard>
        {shown ? (
          ALERT_SWITCHES.map((item, index) => (
            <View key={item.key} style={[styles.row, index > 0 && styles.divider]}>
              <View style={styles.text}>
                <Text style={styles.title}>{item.title}</Text>
                <Text style={styles.hint}>{item.hint}</Text>
              </View>
              <NativeToggle
                accessibilityLabel={`${item.title} alerts`}
                value={shown[item.key]}
                disabled={save.pending}
                onValueChange={(on) => void change(item.key, on)}
              />
            </View>
          ))
        ) : (
          <Note>
            {loaded.loading
              ? "Loading your alert settings…"
              : loaded.missing
                ? "Alert settings are not available yet."
                : "Your alert settings could not be loaded."}
          </Note>
        )}
        <NativeError error={loaded.error} />
        <NativeError error={save.error} />
      </NativeCard>
    </View>
  );
}

const styles = StyleSheet.create({
  section: {
    gap: 8,
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingVertical: 4,
  },
  divider: {
    marginTop: 6,
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: brand.line,
  },
  text: {
    flex: 1,
    gap: 2,
  },
  title: {
    color: brand.navy,
    fontSize: 14,
    fontWeight: "700",
  },
  hint: {
    color: brand.muted,
    fontSize: 12,
  },
});
