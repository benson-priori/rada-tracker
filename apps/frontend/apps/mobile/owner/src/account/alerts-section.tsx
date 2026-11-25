import { ALERT_SWITCHES, type AlertSwitch, createAlertPreferences, withSwitch } from "@rada/alerts";
import type { AlertPreferencesOut } from "@rada/contracts";
import { brand, brandFonts } from "@rada/design-tokens";
import { useNativeMutation } from "@rada/native-runtime";
import { NativeError } from "@rada/ui-native";
import { useCallback, useEffect, useMemo, useState } from "react";
import { StyleSheet, Switch, Text, View } from "react-native";

import { useOwnerSession } from "../context";
import { useOperationQuery } from "../map/data";
import { Card, Note, Section } from "../map/parts";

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
      <Section title="Alerts" />
      <Card>
        {shown ? (
          ALERT_SWITCHES.map((item) => (
            <View key={item.key} style={styles.row}>
              <View style={styles.text}>
                <Text style={styles.title}>{item.title}</Text>
                <Text style={styles.hint}>{item.hint}</Text>
              </View>
              <Switch
                accessibilityLabel={`${item.title} alerts`}
                value={shown[item.key]}
                disabled={save.pending}
                onValueChange={(on) => void change(item.key, on)}
                trackColor={{ false: brand.line, true: brand.orange }}
                thumbColor={brand.paper}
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
      </Card>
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
    minHeight: 56,
  },
  text: {
    flex: 1,
    gap: 2,
  },
  title: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 16,
  },
  hint: {
    color: brand.muted,
    fontFamily: brandFonts.text,
    fontSize: 14,
  },
});
