import { colors } from "@rada/design-tokens";
import type { NativePush, PushStatus } from "@rada/native-runtime";
import { useCallback } from "react";
import { Linking, StyleSheet, Switch, Text, View } from "react-native";

import { NativeButton, NativeCard, NativeLabel } from "./controls";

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
    <NativeCard>
      <NativeLabel>Alerts on this phone</NativeLabel>
      <View style={styles.row}>
        <Text style={styles.name}>Push alerts</Text>
        <Switch
          accessibilityLabel="Push alerts on this phone"
          value={push.status === "on"}
          disabled={!settable || push.busy}
          onValueChange={toggle}
          trackColor={{ true: colors.accent, false: colors.line }}
        />
      </View>
      <Text style={styles.detail}>{DETAIL[push.status]}</Text>
      {push.status === "denied" ? (
        <NativeButton label="Open phone settings" onPress={openSettings} />
      ) : null}
      {push.failed ? (
        <Text accessibilityRole="alert" style={styles.detail}>
          The change was not confirmed. Check your connection and try again.
        </Text>
      ) : null}
    </NativeCard>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12 },
  name: { color: colors.ink, fontSize: 18, fontWeight: "600", marginVertical: 6 },
  detail: { color: colors.muted, fontSize: 13, lineHeight: 21, marginVertical: 4 },
});
