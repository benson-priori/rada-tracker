import { formatCountdown, serverNowMs } from "@rada/api-client";
import { useEffect, useState } from "react";

import {
  CODE_LIFETIME_MINUTES,
  codeProblem,
  isCompleteCode,
  type ResendHold,
  resendSecondsLeft,
} from "./rules";
import { Body, CodeField, Heading, LinkButton, PrimaryButton, Problem } from "./ui";

function useResendCountdown(hold: ResendHold | null): number {
  const [now, setNow] = useState(() => serverNowMs());
  const left = resendSecondsLeft(hold, now);
  useEffect(() => {
    if (left === 0) {
      return;
    }
    const timer = setInterval(() => setNow(serverNowMs()), 500);

    return () => clearInterval(timer);
  }, [left]);

  return left;
}

/** One field for the six-digit email code, so the phone can fill it from the message, with a resend timer. */
export function CodeStep({
  email,
  hold,
  busy,
  error,
  submitLabel,
  onSubmit,
  onResend,
  onChangeEmail,
}: {
  email: string;
  hold: ResendHold | null;
  busy: boolean;
  error: unknown;
  submitLabel: string;
  onSubmit: (code: string) => void;
  onResend: () => void;
  onChangeEmail: () => void;
}) {
  const [code, setCode] = useState("");
  const wait = useResendCountdown(hold);
  const submit = () => {
    if (isCompleteCode(code)) {
      onSubmit(code);
    }
  };

  return (
    <>
      <Heading>Enter the code</Heading>
      <Body>
        {`We emailed ${email}. If it can use this app, the email has a six digit code that expires in ${CODE_LIFETIME_MINUTES} minutes; if not, it says why.`}
      </Body>
      <CodeField value={code} onChange={setCode} onSubmit={submit} />
      <Problem error={codeProblem(error, hold, wait)} />
      <PrimaryButton
        label={busy ? "Please wait…" : submitLabel}
        disabled={busy || !isCompleteCode(code)}
        onPress={submit}
      />
      <LinkButton
        label={wait > 0 ? `Send a new code in ${formatCountdown(wait)}` : "Send a new code"}
        disabled={busy || wait > 0}
        onPress={onResend}
      />
      <LinkButton label="Change email" disabled={busy} onPress={onChangeEmail} />
    </>
  );
}

/** A new phone spends its first code on registering, so it needs a second one. Shown until that one is sent. */
export function NextCodeStep({
  email,
  hold,
  busy,
  error,
  onSend,
  onChangeEmail,
}: {
  email: string;
  hold: ResendHold | null;
  busy: boolean;
  error: unknown;
  onSend: () => void;
  onChangeEmail: () => void;
}) {
  const wait = useResendCountdown(hold);

  return (
    <>
      <Heading>One more code</Heading>
      <Body>{`This phone is now registered. To finish, we need to send one more code to ${email}.`}</Body>
      <Problem error={codeProblem(error, hold, wait)} />
      <PrimaryButton
        label={
          busy ? "Please wait…" : wait > 0 ? `Send code in ${formatCountdown(wait)}` : "Send code"
        }
        disabled={busy || wait > 0}
        onPress={onSend}
      />
      <LinkButton label="Change email" disabled={busy} onPress={onChangeEmail} />
    </>
  );
}
