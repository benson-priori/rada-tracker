import { useEffect, useState } from "react";

import { glance } from "./biometric";
import { FingerprintIcon } from "./icons";
import type { SignedIn } from "./sign-in";
import { AuthSheet, Body, Heading, PrimaryButton, Problem, SheetChoice, SheetMark } from "./ui";

/** After a PIN sign-in: says what changed, keeps a stored PIN current, and asks once to use the fingerprint. */
export function AfterSignIn({ result, onClose }: { result: SignedIn; onClose: () => void }) {
  const [offer, setOffer] = useState(false);
  const [checked, setChecked] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void (async () => {
      const [offered, on, available] = await Promise.all([
        glance.wasOffered(),
        glance.isOn(),
        glance.available(),
      ]);
      if (on && result.notice) {
        await glance.turnOn(result.pin).catch(() => glance.turnOff());
      }
      if (live) {
        setOffer(!result.viaGlance && !offered && !on && available);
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
    <AuthSheet
      visible={checked && (offer || Boolean(result.notice))}
      onDismiss={() => void notNow()}
    >
      {result.notice ? <Body>{result.notice}</Body> : null}
      {offer ? (
        <>
          <SheetMark>
            <FingerprintIcon size={64} />
          </SheetMark>
          <Heading>Allow use of biometrics</Heading>
          <Body>
            Allow Rada to use your saved biometrics to unlock the app in your next session.
          </Body>
          <Problem error={problem} />
          <SheetChoice
            cancelLabel="Cancel"
            confirmLabel="Confirm"
            onCancel={() => void notNow()}
            onConfirm={() => void turnOn()}
          />
        </>
      ) : (
        <PrimaryButton label="Done" onPress={onClose} />
      )}
    </AuthSheet>
  );
}
