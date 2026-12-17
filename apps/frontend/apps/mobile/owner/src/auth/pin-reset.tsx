import { ApiError } from "@rada/api-client";
import { PinStatusOutSchema } from "@rada/contracts";
import type { NativeSession } from "@rada/native-runtime";
import { useEffect, useRef, useState } from "react";

import { useCodeSender } from "./code-sender";
import { CodeStep, NextCodeStep } from "./code-step";
import { pinGateway } from "./gateway";
import { NewPin } from "./new-pin";
import { EmailStep } from "./phone-step";
import { registerPhone } from "./registration";
import { pinUpdatedText } from "./rules";
import { Body, Heading, LinkButton, Notice, PrimaryButton, Problem } from "./ui";

type Step = "email" | "code" | "pin" | "pending" | "done";

const ACCOUNT_ADDRESS = "the address registered to your account";

/** What the screen says the code is going to. The API masks the address, so the whole one never comes to the phone
 *  for this screen; `undefined` is before it has answered, when the sentence names no address rather than one the
 *  next render would replace, and `null` is an account it names none for. */
function confirmationText(masked: string | null | undefined): string {
  return masked === undefined
    ? "We will send a six digit code by email to confirm it is you."
    : `We will send a six digit code by email to ${masked ?? ACCOUNT_ADDRESS} to confirm it is you.`;
}

/** Email, then the six-digit code, then a new PIN twice. The server checks the code and the PIN together and signs out
 *  every other session. A phone that has never signed in registers with the first code and confirms with a second. */
export function PinReset({
  session,
  fixedEmail,
  initialEmail,
  onUpdated,
  onFinish,
  onCancel,
  firstPin = false,
}: {
  session: NativeSession;
  fixedEmail: string | null;
  initialEmail: string;
  onUpdated: (pin: string, notice: string) => void;
  onFinish: () => void;
  onCancel: () => void;
  firstPin?: boolean;
}) {
  const [step, setStep] = useState<Step>("email");
  const [email, setEmail] = useState<string | null>(fixedEmail);
  const [codeEmail, setCodeEmail] = useState<string | null | undefined>(undefined);
  const codes = useCodeSender(session);
  const [pinAttempt, setPinAttempt] = useState(0);
  const [registered, setRegistered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  const code = useRef("");
  useEffect(() => {
    if (!fixedEmail) {
      return;
    }
    let live = true;
    void session.http
      .request("/me/pin", PinStatusOutSchema)
      .then((status) => (live ? setCodeEmail(status.code_email) : undefined))
      .catch(() => (live ? setCodeEmail(null) : undefined));

    return () => {
      live = false;
    };
  }, [fixedEmail, session]);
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
  const send = async (target: string) => {
    await codes.send(target);
    setEmail(target);
    setStep("code");
  };
  const acceptCode = (value: string) =>
    run(async () => {
      if (!email) {
        return;
      }
      const device = await session.device();
      if (device?.email === email) {
        code.current = value;
        setStep("pin");

        return;
      }
      const enrolment = await registerPhone(session, email, value);
      codes.spent();
      await enrolment.finish();
      if (enrolment.pending) {
        setStep("pending");

        return;
      }
      setRegistered(true);
      await send(email);
    });
  const save = (pin: string) =>
    run(async () => {
      let others = 0;
      try {
        await session.signInWithDevice(async (own, http) => {
          const result = await pinGateway.reset(http, own, code.current, pin);
          others = result.othersSignedOut;

          return result.pair;
        });
      } catch (caught) {
        setPinAttempt((value) => value + 1);
        if (caught instanceof ApiError && caught.code === "invalid_code") {
          setStep("code");
        }
        throw caught;
      }
      code.current = "";
      const text = pinUpdatedText(others, firstPin);
      setNotice(text);
      setStep("done");
      onUpdated(pin, text);
    });

  if (step === "email") {
    return fixedEmail ? (
      <>
        <Heading>{firstPin ? "Set your PIN" : "Change your PIN"}</Heading>
        <Body>{confirmationText(codeEmail)}</Body>
        <Problem error={error} />
        <PrimaryButton
          label={busy ? "Please wait…" : "Send code"}
          disabled={busy}
          onPress={() => void run(() => send(fixedEmail))}
        />
        <LinkButton label="Cancel" disabled={busy} onPress={onCancel} />
      </>
    ) : (
      <>
        <EmailStep
          title={firstPin ? "Set your PIN" : "Reset your PIN"}
          body="Enter the email address registered to your account. We will send a code by email."
          initial={initialEmail}
          busy={busy}
          error={error}
          submitLabel="Send code"
          onSubmit={(target) => void run(() => send(target))}
        />
        <LinkButton label="Cancel" disabled={busy} onPress={onCancel} />
      </>
    );
  }
  const shownEmail = fixedEmail ? (codeEmail ?? ACCOUNT_ADDRESS) : email;
  if (step === "code" && email && shownEmail && registered && !codes.waiting) {
    return (
      <NextCodeStep
        email={shownEmail}
        hold={codes.hold}
        busy={busy}
        error={error}
        onSend={() => void run(() => send(email))}
        onChangeEmail={fixedEmail ? onCancel : () => setStep("email")}
      />
    );
  }
  if (step === "code" && email && shownEmail) {
    return (
      <>
        {registered ? (
          <Notice>
            This phone is now registered. Enter the new code we just sent to your email to finish.
          </Notice>
        ) : null}
        <CodeStep
          key={codes.round}
          email={shownEmail}
          hold={codes.hold}
          busy={busy}
          error={error}
          submitLabel="Next"
          onSubmit={(value) => void acceptCode(value)}
          onResend={() => void run(() => send(email))}
          onChangeEmail={fixedEmail ? onCancel : () => setStep("email")}
        />
      </>
    );
  }
  if (step === "pin") {
    return (
      <>
        <NewPin
          key={pinAttempt}
          title={firstPin ? "Choose your PIN" : "Choose a new PIN"}
          busy={busy}
          onChosen={(pin) => void save(pin)}
        />
        <Problem error={error} />
      </>
    );
  }
  if (step === "pending") {
    return (
      <>
        <Heading>Waiting for approval</Heading>
        <Notice>
          This phone is waiting for approval from the Rada office. Once they approve it, reset your
          PIN again from this phone.
        </Notice>
        <PrimaryButton label="Done" onPress={onCancel} />
      </>
    );
  }

  return (
    <>
      <Heading>{firstPin ? "PIN set" : "PIN updated"}</Heading>
      <Body>{notice}</Body>
      <PrimaryButton label="Done" onPress={onFinish} />
    </>
  );
}
