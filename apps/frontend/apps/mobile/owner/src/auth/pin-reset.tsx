import { ApiError } from "@rada/api-client";
import type { NativeSession } from "@rada/native-runtime";
import { useRef, useState } from "react";

import { CodeStep } from "./code-step";
import { pinGateway } from "./gateway";
import { NewPin } from "./new-pin";
import { PhoneStep } from "./phone-step";
import { registerPhone } from "./registration";
import { pinUpdatedText } from "./rules";
import { Body, Heading, LinkButton, Notice, PrimaryButton, Problem } from "./ui";

type Step = "phone" | "code" | "pin" | "pending" | "done";

/** Phone, then the SMS code, then a new PIN twice. The server checks the code and the PIN together and signs out
 *  every other session. A phone that has never signed in registers with the first code and confirms with a second. */
export function PinReset({
  session,
  fixedPhone,
  initialPhone,
  onUpdated,
  onFinish,
  onCancel,
  firstPin = false,
}: {
  session: NativeSession;
  fixedPhone: string | null;
  initialPhone: string;
  onUpdated: (pin: string, notice: string) => void;
  onFinish: () => void;
  onCancel: () => void;
  firstPin?: boolean;
}) {
  const [step, setStep] = useState<Step>("phone");
  const [phone, setPhone] = useState<string | null>(fixedPhone);
  const [sentAt, setSentAt] = useState<number | null>(null);
  const [round, setRound] = useState(0);
  const [registered, setRegistered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  const code = useRef("");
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
    await session.sendCode(target);
    setPhone(target);
    setSentAt(performance.now());
    setRound((value) => value + 1);
    setStep("code");
  };
  const acceptCode = (value: string) =>
    run(async () => {
      if (!phone) {
        return;
      }
      const device = await session.device();
      if (device?.phone === phone) {
        code.current = value;
        setStep("pin");

        return;
      }
      const enrolment = await registerPhone(session, phone, value);
      await enrolment.finish();
      if (enrolment.pending) {
        setStep("pending");

        return;
      }
      setRegistered(true);
      await send(phone);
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
        setRound((value) => value + 1);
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

  if (step === "phone") {
    return fixedPhone ? (
      <>
        <Heading>{firstPin ? "Set your PIN" : "Change your PIN"}</Heading>
        <Body>{`We will send a six digit code by SMS to ${fixedPhone} to confirm it is you.`}</Body>
        <Problem error={error} />
        <PrimaryButton
          label={busy ? "Please wait…" : "Send code"}
          disabled={busy}
          onPress={() => void run(() => send(fixedPhone))}
        />
        <LinkButton label="Cancel" disabled={busy} onPress={onCancel} />
      </>
    ) : (
      <>
        <PhoneStep
          title={firstPin ? "Set your PIN" : "Reset your PIN"}
          body="Enter the phone number registered to your account. We will send a code by SMS."
          initial={initialPhone}
          busy={busy}
          error={error}
          submitLabel="Send code"
          onSubmit={(target) => void run(() => send(target))}
        />
        <LinkButton label="Cancel" disabled={busy} onPress={onCancel} />
      </>
    );
  }
  if (step === "code" && phone) {
    return (
      <>
        {registered ? (
          <Notice>This phone is now registered. Enter the new code we just sent to finish.</Notice>
        ) : null}
        <CodeStep
          key={round}
          phone={phone}
          sentAt={sentAt}
          busy={busy}
          error={error}
          submitLabel="Next"
          onSubmit={(value) => void acceptCode(value)}
          onResend={() => void run(() => send(phone))}
          onChangeNumber={fixedPhone ? onCancel : () => setStep("phone")}
        />
      </>
    );
  }
  if (step === "pin") {
    return (
      <>
        <NewPin
          key={round}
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
