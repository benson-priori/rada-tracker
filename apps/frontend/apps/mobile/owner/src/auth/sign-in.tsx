import type { DeviceCredentials } from "@rada/contracts";
import type { NativeSession } from "@rada/native-runtime";
import { useEffect, useState } from "react";

import { useCodeSender } from "./code-sender";
import { CodeStep, NextCodeStep } from "./code-step";
import { pinGateway } from "./gateway";
import { EmailStep } from "./phone-step";
import { PinEntry } from "./pin-entry";
import { PinReset } from "./pin-reset";
import { registerPhone } from "./registration";
import { AuthFrame, Body, Heading, Notice, PrimaryButton, Wordmark } from "./ui";

export interface SignedIn {
  pin: string;
  viaGlance: boolean;
  notice: string | null;
}

type Stage = "checking" | "welcome" | "email" | "code" | "confirm" | "pending" | "pin" | "reset";

/** Signed out. A phone that has signed in before opens on the PIN pad. A new phone registers with an email code, then
 *  goes to the PIN pad when the account has a PIN, or confirms with a second code and chooses one once signed in. */
export function OwnerSignIn({
  session,
  startAtEmail,
  onSignedIn,
}: {
  session: NativeSession;
  startAtEmail: boolean;
  onSignedIn: (result: SignedIn) => void;
}) {
  const [stage, setStage] = useState<Stage>("checking");
  const [firstPin, setFirstPin] = useState(false);
  const [device, setDevice] = useState<DeviceCredentials | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const codes = useCodeSender(session);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    void session.device().then((stored) => {
      if (live) {
        setDevice(stored);
        setStage(stored && !startAtEmail ? "pin" : "welcome");
      }
    });

    return () => {
      live = false;
    };
  }, [session, startAtEmail]);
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
    await codes.send(target);
    setEmail(target);
    setStage(next);
  };
  const continueWith = (target: string) => {
    if (device?.email === target) {
      setEmail(target);
      setStage("pin");

      return;
    }
    void run(() => send(target, "code"));
  };
  const register = (code: string) =>
    run(async () => {
      if (!email) {
        return;
      }
      const enrolment = await registerPhone(session, email, code);
      codes.spent();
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
        setStage("confirm");
        await codes.send(email);
      }
    });
  const confirm = (code: string) =>
    run(async () => {
      if (email) {
        await session.verifyCode(email, code);
      }
    });

  return (
    <AuthFrame>
      {stage === "checking" ? null : stage === "welcome" ? (
        <>
          <Wordmark />
          <Heading>Let&apos;s stay connected</Heading>
          <Body>Every bus, every trip and every shilling, live on your phone.</Body>
          <PrimaryButton label="Get started" onPress={() => setStage("email")} />
        </>
      ) : stage === "email" ? (
        <>
          <Wordmark />
          <EmailStep
            title="Your fleet, live."
            body="Sign in with the email address registered to your Rada account."
            initial=""
            busy={busy}
            error={error}
            submitLabel="Continue"
            onSubmit={continueWith}
          />
        </>
      ) : stage === "confirm" && email && !codes.waiting ? (
        <NextCodeStep
          email={email}
          hold={codes.hold}
          busy={busy}
          error={error}
          onSend={() => void run(() => codes.send(email))}
          onChangeEmail={() => setStage("email")}
        />
      ) : (stage === "code" || stage === "confirm") && email ? (
        <>
          {stage === "confirm" ? (
            <Notice>
              This phone is now registered. Enter the new code we just sent to your email, then
              choose your PIN.
            </Notice>
          ) : null}
          <CodeStep
            key={codes.round}
            email={email}
            hold={codes.hold}
            busy={busy}
            error={error}
            submitLabel="Continue"
            onSubmit={(code) => void (stage === "code" ? register(code) : confirm(code))}
            onResend={() => void run(() => send(email, stage))}
            onChangeEmail={() => setStage("email")}
          />
        </>
      ) : stage === "pending" ? (
        <>
          <Heading>Waiting for approval</Heading>
          <Notice>
            This phone is waiting for approval from the Rada office. Once they approve it, sign in
            again.
          </Notice>
          <PrimaryButton label="Back" onPress={() => setStage("email")} />
        </>
      ) : stage === "reset" ? (
        <PinReset
          session={session}
          fixedEmail={null}
          initialEmail={device?.email ?? email ?? ""}
          onUpdated={(pin, notice) => onSignedIn({ pin, viaGlance: false, notice })}
          onFinish={() => undefined}
          onCancel={() => setStage(device ? "pin" : "email")}
          firstPin={firstPin}
        />
      ) : (
        <PinEntry
          session={session}
          email={device?.email ?? email}
          onSignedIn={(pin, viaGlance) => onSignedIn({ pin, viaGlance, notice: null })}
          onForgot={() => {
            setFirstPin(false);
            setStage("reset");
          }}
          onNoPin={() => {
            setFirstPin(true);
            setStage("reset");
          }}
          onChangeEmail={() => setStage("email")}
        />
      )}
    </AuthFrame>
  );
}
