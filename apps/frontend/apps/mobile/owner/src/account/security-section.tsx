import { brand } from "@rada/design-tokens";
import { NativeCard, NativeSectionHeader, NativeToggle } from "@rada/ui-native";
import { useNavigation } from "@react-navigation/native";
import { useCallback, useEffect, useState } from "react";
import { Modal, StyleSheet, Text, View } from "react-native";

import { glance } from "../auth/biometric";
import { PinEntry } from "../auth/pin-entry";
import { GLANCE_WORDS, type GlanceKind } from "../auth/rules";
import { AuthFrame, LinkButton } from "../auth/ui";
import { useOwnerSession } from "../context";

/** Face or fingerprint unlock on and off, and Change PIN through an email code. Turning it on asks for the PIN first, which
 *  the server checks, so only the owner's real PIN is ever stored. */
export function SecuritySection() {
  const session = useOwnerSession();
  const navigation = useNavigation();
  const [available, setAvailable] = useState<boolean | null>(null);
  const [on, setOn] = useState(false);
  const [kind, setKind] = useState<GlanceKind>("faceOrFingerprint");
  const [asking, setAsking] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    const [canUse, enabled, phoneKind, device] = await Promise.all([
      glance.available(),
      glance.isOn(),
      glance.kind(),
      session.device(),
    ]);
    setAvailable(canUse);
    setKind(phoneKind);
    setOn(enabled);
    setEmail(device?.email ?? null);
  }, [session]);
  useEffect(() => {
    void refresh().catch(() => undefined);
  }, [refresh]);
  const toggle = async (next: boolean) => {
    if (next) {
      setAsking(true);
    } else {
      await glance.turnOff();
      await refresh();
    }
  };
  const confirmed = async (pin: string) => {
    setAsking(false);
    await glance.turnOn(pin).catch(() => undefined);
    await refresh();
  };

  const toChangePin = () => {
    setAsking(false);
    navigation.navigate("ChangePin");
  };

  if (session.demo) {
    return null;
  }

  return (
    <View style={styles.section}>
      <NativeSectionHeader title="Security" />
      <NativeCard>
        <View style={styles.row}>
          <View style={styles.text}>
            <Text style={styles.title}>{GLANCE_WORDS[kind].title}</Text>
            <Text style={styles.detail}>
              {available === false ? "Turn on in phone settings." : "PIN always works too."}
            </Text>
          </View>
          <NativeToggle
            accessibilityLabel={`Sign in with ${GLANCE_WORDS[kind].name}`}
            value={on}
            disabled={!available}
            onValueChange={(next) => void toggle(next)}
          />
        </View>
        <Modal visible={asking} animationType="slide" onRequestClose={() => setAsking(false)}>
          <AuthFrame>
            <PinEntry
              session={session}
              email={email}
              onSignedIn={(pin) => void confirmed(pin)}
              onForgot={toChangePin}
              onNoPin={toChangePin}
              onChangeEmail={() => setAsking(false)}
            />
            <LinkButton label="Cancel" onPress={() => setAsking(false)} />
          </AuthFrame>
        </Modal>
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
  text: {
    flex: 1,
    gap: 2,
  },
  title: {
    fontSize: 14,
    fontWeight: "700",
    color: brand.navy,
  },
  detail: {
    fontSize: 12,
    color: brand.muted,
  },
});
