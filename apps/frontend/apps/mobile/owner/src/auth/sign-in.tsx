import type { DeviceCredentials } from "@rada/contracts";
import type { NativeSession } from "@rada/native-runtime";
import { useEffect, useState } from "react";

import { CodeStep } from "./code-step";
import { pinGateway } from "./gateway";
import { PhoneStep } from "./phone-step";
import { PinEntry } from "./pin-entry";
import { PinReset } from "./pin-reset";
import { registerPhone } from "./registration";
import { AuthFrame, Body, Heading, Notice, PrimaryButton, Wordmark } from "./ui";

export interface SignedIn {
  pin: string;
  viaGlance: boolean;
  notice: string | null;
}

type Stage = "checking" | "welcome" | "phone" | "code" | "confirm" | "pending" | "pin" | "reset";

/** Signed out. A phone that has signed in before opens on the PIN pad. A new phone registers with an SMS code, then
 *  goes to the PIN pad when the account has a PIN, or confirms with a second code and chooses one once signed in. */
export function OwnerSignIn({
  session,
  startAtPhone,
  onSignedIn,
}: {
  session: NativeSession;
  startAtPhone: boolean;
  onSignedIn: (result: SignedIn) => void;
}) {
  const [stage, setStage] = useState<Stage>("checking");
  const [firstPin, setFirstPin] = useState(false);
  const [device, setDevice] = useState<DeviceCredentials | null>(null);
  const [phone, setPhone] = useState<string | null>(null);
  const [sentAt, setSentAt] = useState<number | null>(null);
  const [round, setRound] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    void session.device().then((stored) => {
      if (live) {
        setDevice(stored);
        setStage(stored && !startAtPhone ? "pin" : "welcome");
      }
    });

    return () => {
      live = false;
    };
  }, [session, startAtPhone]);
  const run = async (work: () => Promise<void>) => {
    if (busy) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  };
  const send = async (target: string, next: Stage) => {
    await session.sendCode(target);
    setPhone(target);
    setSentAt(performance.now());
    setRound((value) => value + 1);
    setStage(next);
  };
  const continueWith = (target: string) => {
    if (device?.phone === target) {
      setPhone(target);
      setStage("pin");

      return;
    }
    void run(() => send(target, "code"));
  };
  const register = (code: string) =>
    run(async () => {
      if (!phone) {
        return;
      }
      const enrolment = await registerPhone(session, phone, code);
      let hasPin = false;
      try {
        hasPin = !enrolment.pending && (await pinGateway.isSet(enrolment.http));
      } finally {
        await enrolment.finish();
      }
      setDevice(await session.device());
      if (enrolment.pending) {
        setStage("pending");
      } else if (hasPin) {
        setStage("pin");
      } else {
        await send(phone, "confirm");
      }
    });
  const confirm = (code: string) =>
    run(async () => {
      if (phone) {
        await session.verifyCode(phone, code);
      }
    });

  return (
    <AuthFrame>
      {stage === "checking" ? null : stage === "welcome" ? (
        <>
          <Wordmark />
          <Heading>Let&apos;s stay connected</Heading>
          <Body>Every bus, every trip and every shilling, live on your phone.</Body>
          <PrimaryButton label="Get started" onPress={() => setStage("phone")} />
        </>
      ) : stage === "phone" ? (
        <>
          <Wordmark />
          <PhoneStep
            title="Your fleet, live."
            body="Sign in with the phone number registered to your Rada account."
            initial=""
            busy={busy}
            error={error}
            submitLabel="Continue"
            onSubmit={continueWith}
          />
        </>
      ) : (stage === "code" || stage === "confirm") && phone ? (
        <>
          {stage === "confirm" ? (
            <Notice>
              This phone is now registered. Enter the new code we just sent, then choose your PIN.
            </Notice>
          ) : null}
          <CodeStep
            key={round}
            phone={phone}
            sentAt={sentAt}
            busy={busy}
            error={error}
            submitLabel="Continue"
            onSubmit={(code) => void (stage === "code" ? register(code) : confirm(code))}
            onResend={() => void run(() => send(phone, stage))}
            onChangeNumber={() => setStage("phone")}
          />
        </>
      ) : stage === "pending" ? (
        <>
          <Heading>Waiting for approval</Heading>
          <Notice>
            This phone is waiting for approval from the Rada office. Once they approve it, sign in
            again.
          </Notice>
          <PrimaryButton label="Back" onPress={() => setStage("phone")} />
        </>
      ) : stage === "reset" ? (
        <PinReset
          session={session}
          fixedPhone={null}
          initialPhone={device?.phone ?? phone ?? ""}
          onUpdated={(pin, notice) => onSignedIn({ pin, viaGlance: false, notice })}
          onFinish={() => undefined}
          onCancel={() => setStage(device ? "pin" : "phone")}
          firstPin={firstPin}
        />
      ) : (
        <PinEntry
          session={session}
          phone={device?.phone ?? phone}
          onSignedIn={(pin, viaGlance) => onSignedIn({ pin, viaGlance, notice: null })}
          onForgot={() => {
            setFirstPin(false);
            setStage("reset");
          }}
          onNoPin={() => {
            setFirstPin(true);
            setStage("reset");
          }}
          onChangeNumber={() => setStage("phone")}
        />
      )}
    </AuthFrame>
  );
}
