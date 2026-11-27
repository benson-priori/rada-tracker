import { brand } from "@rada/design-tokens";
import type { NativePush, PushStatus } from "@rada/native-runtime";
import { useCallback } from "react";
import { Linking, StyleSheet, Text, View } from "react-native";

import { NativeButton, NativeCard, NativeSectionHeader, NativeToggle } from "./controls";

const DETAIL: Record<PushStatus, string> = {
  on: "This phone shows an alert as soon as something needs you.",
  off: "Turn on to get Rada alerts on this phone.",
  denied: "Notifications for Rada are blocked in this phone's settings.",
  unavailable: "Alerts on this phone need the installed app on a real phone, not sample data.",
  not_configured: "This build of the app cannot receive alerts yet.",
};

export function NativePushCard({ push }: { push: NativePush }) {
  const { setEnabled } = push;
  const toggle = useCallback((on: boolean) => void setEnabled(on), [setEnabled]);
  const openSettings = useCallback(() => void Linking.openSettings(), []);
  const settable = push.status === "on" || push.status === "off" || push.status === "denied";

  return (
    <View style={styles.section}>
      <NativeSectionHeader title="Alerts on this phone" />
      <NativeCard>
        <View style={styles.row}>
          <View style={styles.body}>
            <Text style={styles.title}>Push alerts</Text>
            <Text style={styles.sub}>{DETAIL[push.status]}</Text>
          </View>
          <NativeToggle
            accessibilityLabel="Push alerts on this phone"
            value={push.status === "on"}
            disabled={!settable || push.busy}
            onValueChange={toggle}
          />
        </View>
        {push.status === "denied" ? (
          <NativeButton label="Open phone settings" onPress={openSettings} />
        ) : null}
        {push.failed ? (
          <Text accessibilityRole="alert" style={styles.sub}>
            The change was not confirmed. Check your connection and try again.
          </Text>
        ) : null}
      </NativeCard>
    </View>
  );
}

const styles = StyleSheet.create({
  section: { gap: 8 },
  row: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
    paddingVertical: 4,
  },
  body: { flex: 1, gap: 2 },
  title: { color: brand.navy, fontSize: 14, fontWeight: "700" },
  sub: { color: brand.muted, fontSize: 12, lineHeight: 17 },
});
