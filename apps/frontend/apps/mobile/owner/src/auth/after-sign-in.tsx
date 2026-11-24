import { brand } from "@rada/design-tokens";
import { useEffect, useState } from "react";
import { Modal, StyleSheet, View } from "react-native";

import { glance, type GlanceSupport } from "./biometric";
import type { SignedIn } from "./sign-in";
import { authStyles, Body, Heading, LinkButton, PrimaryButton, Problem } from "./ui";

/** After a PIN sign-in: says what changed, keeps a stored PIN current, and offers a face or fingerprint once. */
export function AfterSignIn({ result, onClose }: { result: SignedIn; onClose: () => void }) {
  const [offer, setOffer] = useState<GlanceSupport | null>(null);
  const [checked, setChecked] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void (async () => {
      const [offered, on, support] = await Promise.all([
        glance.wasOffered(),
        glance.isOn(),
        glance.support(),
      ]);
      if (on && result.notice) {
        await glance.turnOn(result.pin).catch(() => glance.turnOff());
      }
      if (live) {
        setOffer(!result.viaGlance && !offered && !on && support.available ? support : null);
        setChecked(true);
      }
    })().catch(() => setChecked(true));

    return () => {
      live = false;
    };
  }, [result]);
  useEffect(() => {
    if (checked && !offer && !result.notice) {
      onClose();
    }
  }, [checked, offer, result.notice, onClose]);
  const turnOn = async () => {
    try {
      await glance.turnOn(result.pin);
      onClose();
    } catch {
      setProblem("That did not turn on. You can try again from Account.");
    }
  };
  const notNow = async () => {
    await glance.markOffered();
    onClose();
  };

  return (
    <Modal
      transparent
      visible={checked && Boolean(offer || result.notice)}
      animationType="slide"
      onRequestClose={() => void notNow()}
    >
      <View style={styles.scrim}>
        <View style={authStyles.sheet}>
          {result.notice ? <Body>{result.notice}</Body> : null}
          {offer ? (
            <>
              <Heading>Sign in with a glance</Heading>
              <Body>{`Use ${offer.label} instead of typing your PIN. Your PIN still works, and you can turn this off in Account.`}</Body>
              <Problem error={problem} />
              <PrimaryButton label="Turn on" onPress={() => void turnOn()} />
              <LinkButton label="Not now" onPress={() => void notNow()} />
            </>
          ) : (
            <PrimaryButton label="Done" onPress={onClose} />
          )}
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  scrim: {
    flex: 1,
    justifyContent: "flex-end",
    padding: 12,
    backgroundColor: `${brand.navy}99`,
  },
});
