import { formatCountdown, formatServerTime, serverNowMs } from "@rada/api-client";
import { useEffect, useState } from "react";

import {
  CODE_LIFETIME_MINUTES,
  isCompleteCode,
  RESEND_GAP_SECONDS,
  resendSecondsLeft,
} from "./rules";
import { Body, CodeField, Heading, LinkButton, PrimaryButton, Problem } from "./ui";

function useResendCountdown(sentAt: number | null): { wait: number; serverTimeText: string } {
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
    serverTimeText: formatServerTime(now),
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
  const { wait, serverTimeText } = useResendCountdown(sentAt);
  const submit = () => {
    if (isCompleteCode(code)) {
      onSubmit(code);
    }
  };

  return (
    <>
      <Heading>Enter the code</Heading>
      <Body>
        {`We sent a six digit code by email to ${email}. It expires in ${CODE_LIFETIME_MINUTES} minutes.`}
      </Body>
      <CodeField value={code} onChange={setCode} onSubmit={submit} />
      <Problem error={error} />
      <PrimaryButton
        label={busy ? "Please wait…" : submitLabel}
        disabled={busy || !isCompleteCode(code)}
        onPress={submit}
      />
      <LinkButton
        label={
          wait > 0
            ? `Send a new code in ${formatCountdown(wait)} (server time ${serverTimeText})`
            : "Send a new code"
        }
        disabled={busy || wait > 0}
        onPress={onResend}
      />
      <LinkButton label="Change email" disabled={busy} onPress={onChangeEmail} />
    </>
  );
}
