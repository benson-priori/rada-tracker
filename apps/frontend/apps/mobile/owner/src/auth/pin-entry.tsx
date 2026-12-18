import { ApiError } from "@rada/api-client";
import type { NativeSession } from "@rada/native-runtime";
import { useCallback, useEffect, useRef, useState } from "react";

import { glance } from "./biometric";
import { pinGateway } from "./gateway";
import { type GlanceKind, PIN_LENGTH, pressPinKey } from "./rules";
import { Body, Heading, LinkButton, Notice, PinPad, Problem } from "./ui";

/** The PIN pad: every PIN, typed or read back after a face or fingerprint check, is checked by the server. */
export function PinEntry({
  session,
  email,
  heading = "Welcome",
  lead = email ? `Enter your Rada PIN for ${email}.` : "Enter your Rada PIN.",
  onSignedIn,
  onForgot,
  onNoPin,
  onChangeEmail,
}: {
  session: NativeSession;
  email: string | null;
  heading?: string;
  lead?: string;
  onSignedIn: (pin: string, viaGlance: boolean) => void;
  onForgot?: () => void;
  onNoPin: () => void;
  onChangeEmail?: () => void;
}) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [glanceKind, setGlanceKind] = useState<GlanceKind | null>(null);
  const [voided, setVoided] = useState(false);
  const running = useRef(false);
  const autoPrompted = useRef(false);
  /** The owner's own screens appear as soon as the server has checked the PIN and the new session is stored on the
   *  phone. Re-reading the account and closing the session this one replaces carry on behind them, so an unlock costs
   *  one round trip and each screen shows its own loading state while its data arrives. The screens wait for the new
   *  session, not just the PIN check: shown any sooner, they read with the session being closed and came up with
   *  "Your session has expired". */
  const check = useCallback(
    async (value: string, viaGlance: boolean) => {
      if (running.current) {
        return;
      }
      running.current = true;
      setBusy(true);
      setError(null);
      try {
        await session.signInWithDevice(
          (device, http) => pinGateway.verify(http, device, value),
          () => onSignedIn(value, viaGlance),
        );
      } catch (caught) {
        if (caught instanceof ApiError && caught.code === "pin_not_set") {
          onNoPin();

          return;
        }
        setError(caught);
        if (viaGlance && caught instanceof ApiError && caught.code === "invalid_pin") {
          await glance.turnOff();
          setGlanceKind(null);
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
      setGlanceKind(null);
      setVoided(true);
    }
  }, [check]);
  /** The face or fingerprint is asked for straight away, in the same turn as the check that it can be used, so the
   *  prompt is not waiting on a render. */
  useEffect(() => {
    if (autoPrompted.current) {
      return;
    }
    autoPrompted.current = true;
    let live = true;
    void (async () => {
      const [on, available, kind] = await Promise.all([
        glance.isOn(),
        glance.available(),
        glance.kind(),
      ]);
      if (live && on && available) {
        setGlanceKind(kind);
        await readGlance();
      }
    })();

    return () => {
      live = false;
    };
  }, [readGlance]);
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
      <Heading>{heading}</Heading>
      <Body>{lead}</Body>
      <PinPad value={pin} onKey={onKey} glance={glanceKind} disabled={busy} />
      {voided ? (
        <Notice>
          The faces or fingerprints on this phone changed, so sign-in with a glance was turned off.
          Enter your PIN and we will offer to turn it back on.
        </Notice>
      ) : null}
      <Problem error={error} />
      {onForgot ? <LinkButton label="Forgot PIN?" onPress={onForgot} disabled={busy} /> : null}
      {onChangeEmail ? (
        <LinkButton label="Change email" onPress={onChangeEmail} disabled={busy} />
      ) : null}
    </>
  );
}
