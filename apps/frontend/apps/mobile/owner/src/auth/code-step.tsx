import { formatCountdown, serverNowMs } from "@rada/api-client";
import { useEffect, useState } from "react";

import {
  CODE_LIFETIME_MINUTES,
  isCompleteCode,
  RESEND_GAP_SECONDS,
  resendSecondsLeft,
} from "./rules";
import { Body, CodeField, Heading, LinkButton, PrimaryButton, Problem } from "./ui";

function useResendCountdown(sentAt: number | null): { wait: number } {
  const [now, setNow] = useState(() => serverNowMs());
  const left = resendSecondsLeft(sentAt, now);
  useEffect(() => {
    if (left === 0) {
      return;
    }
    const timer = setInterval(() => setNow(serverNowMs()), 500);

    return () => clearInterval(timer);
  }, [left]);

  return {
    wait: sentAt === null ? 0 : Math.min(left, RESEND_GAP_SECONDS),
  };
}

/** One field for the six-digit email code, so the phone can fill it from the message, with a resend timer. */
export function CodeStep({
  email,
  sentAt,
  busy,
  error,
  submitLabel,
  onSubmit,
  onResend,
  onChangeEmail,
}: {
  email: string;
  sentAt: number | null;
  busy: boolean;
  error: unknown;
  submitLabel: string;
  onSubmit: (code: string) => void;
  onResend: () => void;
  onChangeEmail: () => void;
}) {
  const [code, setCode] = useState("");
  const { wait } = useResendCountdown(sentAt);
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
      <Problem error={error} />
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
