import { useEffect, useState } from "react";

import {
  CODE_LIFETIME_MINUTES,
  isCompleteCode,
  RESEND_GAP_SECONDS,
  resendSecondsLeft,
} from "./rules";
import { Body, CodeField, Heading, LinkButton, PrimaryButton, Problem } from "./ui";

function useResendCountdown(sentAt: number | null): number {
  const [now, setNow] = useState(() => performance.now());
  const left = resendSecondsLeft(sentAt, now);
  useEffect(() => {
    if (left === 0) {
      return;
    }
    const timer = setInterval(() => setNow(performance.now()), 1000);

    return () => clearInterval(timer);
  }, [left]);

  return sentAt === null ? 0 : Math.min(left, RESEND_GAP_SECONDS);
}

/** One field for the six-digit SMS code, so the phone can fill it from the message, with a resend timer. */
export function CodeStep({
  phone,
  sentAt,
  busy,
  error,
  submitLabel,
  onSubmit,
  onResend,
  onChangeNumber,
}: {
  phone: string;
  sentAt: number | null;
  busy: boolean;
  error: unknown;
  submitLabel: string;
  onSubmit: (code: string) => void;
  onResend: () => void;
  onChangeNumber: () => void;
}) {
  const [code, setCode] = useState("");
  const wait = useResendCountdown(sentAt);
  const submit = () => {
    if (isCompleteCode(code)) {
      onSubmit(code);
    }
  };

  return (
    <>
      <Heading>Enter the code</Heading>
      <Body>
        {`We sent a six digit code by SMS to ${phone}. It expires in ${CODE_LIFETIME_MINUTES} minutes.`}
      </Body>
      <CodeField value={code} onChange={setCode} onSubmit={submit} />
      <Problem error={error} />
      <PrimaryButton
        label={busy ? "Please wait…" : submitLabel}
        disabled={busy || !isCompleteCode(code)}
        onPress={submit}
      />
      <LinkButton
        label={wait > 0 ? `Send a new code in ${wait} s` : "Send a new code"}
        disabled={busy || wait > 0}
        onPress={onResend}
      />
      <LinkButton label="Change number" disabled={busy} onPress={onChangeNumber} />
    </>
  );
}
