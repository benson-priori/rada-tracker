import { brand, brandFonts } from "@rada/design-tokens";
import { NativeCard, NativeLabel } from "@rada/ui-native";
import { useNavigation } from "@react-navigation/native";
import { useCallback, useEffect, useState } from "react";
import { Modal, Pressable, StyleSheet, Switch, Text, View } from "react-native";

import { glance, type GlanceSupport } from "../auth/biometric";
import { PinEntry } from "../auth/pin-entry";
import { AuthFrame, LinkButton } from "../auth/ui";
import { useOwnerSession } from "../context";

/** Face or fingerprint on and off, and Change PIN through an email code. Turning it on asks for the PIN first, which
 *  the server checks, so only the owner's real PIN is ever stored. */
export function SecuritySection() {
  const session = useOwnerSession();
  const navigation = useNavigation();
  const [support, setSupport] = useState<GlanceSupport | null>(null);
  const [on, setOn] = useState(false);
  const [asking, setAsking] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    const [available, enabled, device] = await Promise.all([
      glance.support(),
      glance.isOn(),
      session.device(),
    ]);
    setSupport(available);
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

  return (
    <NativeCard>
      <NativeLabel>Security</NativeLabel>
      {session.demo ? null : (
        <View style={styles.row}>
          <View style={styles.text}>
            <Text style={styles.title}>{support?.label ?? "Face ID or fingerprint"}</Text>
            <Text style={styles.detail}>
              {support?.available === false
                ? "Set up a face or fingerprint in the phone's settings first."
                : "Sign in with a glance. Your PIN always works too."}
            </Text>
          </View>
          <Switch
            accessibilityLabel={`Sign in with ${support?.label ?? "face or fingerprint"}`}
            value={on}
            disabled={!support?.available}
            onValueChange={(next) => void toggle(next)}
            trackColor={{ true: brand.orange, false: brand.line }}
            thumbColor={brand.paper}
          />
        </View>
      )}
      <Pressable
        accessibilityRole="button"
        onPress={() => navigation.navigate("ChangePin")}
        style={({ pressed }) => [styles.row, pressed && styles.pressed]}
      >
        <View style={styles.text}>
          <Text style={styles.title}>Change PIN</Text>
          <Text style={styles.detail}>Confirmed with an email code</Text>
        </View>
        <Text style={styles.chevron}>›</Text>
      </Pressable>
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
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingVertical: 10,
  },
  text: {
    flex: 1,
    gap: 2,
  },
  title: {
    fontFamily: brandFonts.heading,
    fontSize: 16,
    color: brand.navy,
  },
  detail: {
    fontFamily: brandFonts.text,
    fontSize: 14,
    color: brand.muted,
  },
  chevron: {
    fontFamily: brandFonts.heading,
    fontSize: 24,
    color: brand.navy,
  },
  pressed: {
    opacity: 0.7,
  },
});
