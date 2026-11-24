import { ApiError } from "@rada/api-client";
import type { NativeSession } from "@rada/native-runtime";
import { useCallback, useEffect, useRef, useState } from "react";

import { glance } from "./biometric";
import { pinGateway } from "./gateway";
import { PIN_LENGTH, pressPinKey } from "./rules";
import { Body, Heading, LinkButton, Notice, PinPad, Problem } from "./ui";

function lastDigits(phone: string | null): string {
  return phone ? phone.slice(-3) : "";
}

/** The PIN pad: every PIN, typed or read back by a face or fingerprint, is checked by the server. */
export function PinEntry({
  session,
  phone,
  onSignedIn,
  onForgot,
  onNoPin,
  onChangeNumber,
}: {
  session: NativeSession;
  phone: string | null;
  onSignedIn: (pin: string, viaGlance: boolean) => void;
  onForgot: () => void;
  onNoPin: () => void;
  onChangeNumber: () => void;
}) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [glanceLabel, setGlanceLabel] = useState<string | null>(null);
  const [voided, setVoided] = useState(false);
  const running = useRef(false);
  useEffect(() => {
    let live = true;
    void Promise.all([glance.isOn(), glance.support()]).then(([on, support]) => {
      if (live && on && support.available) {
        setGlanceLabel(support.label);
      }
    });

    return () => {
      live = false;
    };
  }, []);
  const check = useCallback(
    async (value: string, viaGlance: boolean) => {
      if (running.current) {
        return;
      }
      running.current = true;
      setBusy(true);
      setError(null);
      try {
        await session.signInWithDevice((device, http) => pinGateway.verify(http, device, value));
        onSignedIn(value, viaGlance);
      } catch (caught) {
        if (caught instanceof ApiError && caught.code === "pin_not_set") {
          onNoPin();

          return;
        }
        setError(caught);
        if (viaGlance && caught instanceof ApiError && caught.code === "invalid_pin") {
          await glance.turnOff();
          setGlanceLabel(null);
        }
      } finally {
        setPin("");
        running.current = false;
        setBusy(false);
      }
    },
    [session, onSignedIn, onNoPin],
  );
  const readGlance = useCallback(async () => {
    const read = await glance.pin();
    if (read.outcome === "pin") {
      await check(read.pin, true);
    } else if (read.outcome === "voided") {
      setGlanceLabel(null);
      setVoided(true);
    }
  }, [check]);
  useEffect(() => {
    if (glanceLabel) {
      void readGlance();
    }
  }, [glanceLabel, readGlance]);
  const onKey = (key: string) => {
    if (key === "glance") {
      void readGlance();

      return;
    }
    const next = pressPinKey(pin, key);
    setPin(next);
    if (next.length === PIN_LENGTH && pin.length < PIN_LENGTH) {
      void check(next, false);
    }
  };

  return (
    <>
      <Heading>Welcome back</Heading>
      <Body>
        {phone
          ? `Enter your Rada PIN for the number ending ${lastDigits(phone)}.`
          : "Enter your Rada PIN."}
      </Body>
      <PinPad value={pin} onKey={onKey} glanceLabel={glanceLabel} disabled={busy} />
      {voided ? (
        <Notice>
          The faces or fingerprints on this phone changed, so sign-in with a glance was turned off.
          Enter your PIN and we will offer to turn it back on.
        </Notice>
      ) : null}
      <Problem error={error} />
      <LinkButton label="Forgot PIN?" onPress={onForgot} disabled={busy} />
      <LinkButton label="Change number" onPress={onChangeNumber} disabled={busy} />
    </>
  );
}
