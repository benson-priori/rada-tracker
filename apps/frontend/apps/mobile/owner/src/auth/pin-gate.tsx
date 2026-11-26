import { ApiError } from "@rada/api-client";
import type { NativeSession } from "@rada/native-runtime";
import { useCallback, useEffect, useState } from "react";
import { Modal } from "react-native";

import { glance } from "./biometric";
import { pinGateway } from "./gateway";
import { NewPin } from "./new-pin";
import { AuthFrame, Problem } from "./ui";

/** Whether the signed-in owner has a PIN: null while asking. A failed check counts as set, so the PIN pad (and its
 *  Forgot PIN? path) still guards the app. */
export function usePinStatus(session: Pick<NativeSession, "actor" | "demo" | "http">) {
  const [pinSet, setPinSet] = useState<boolean | null>(null);
  const userId = session.actor?.user_id ?? null;
  useEffect(() => {
    setPinSet(null);
    if (!userId) {
      return;
    }
    if (session.demo) {
      setPinSet(true);

      return;
    }
    let live = true;
    pinGateway
      .isSet(session.http)
      .catch(() => true)
      .then((set) => live && setPinSet(set))
      .catch(() => undefined);

    return () => {
      live = false;
    };
  }, [userId, session.demo, session.http]);
  const markSet = useCallback(() => setPinSet(true), []);

  return { pinSet, markSet };
}

/** A signed-in owner with no PIN yet chooses one before using the app. */
export function PinGate({
  session,
  onSet,
}: {
  session: NativeSession;
  onSet: (pin: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [attempt, setAttempt] = useState(0);
  const choose = async (pin: string, enableBiometric = false) => {
    setBusy(true);
    setError(null);
    try {
      await pinGateway.set(session.http, pin);
      if (enableBiometric) {
        await glance.turnOn(pin).catch(() => undefined);
      } else {
        await glance.markOffered().catch(() => undefined);
      }
      onSet(pin);
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "pin_already_set") {
        onSet(pin);

        return;
      }
      setError(caught);
      setAttempt((value) => value + 1);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal visible animationType="none" onRequestClose={() => undefined}>
      <AuthFrame>
        <NewPin
          key={attempt}
          title="Choose your PIN"
          busy={busy}
          onChosen={(pin, enableBio) => void choose(pin, enableBio)}
        />
        <Problem error={error} />
      </AuthFrame>
    </Modal>
  );
}
