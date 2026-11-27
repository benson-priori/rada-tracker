"use client";

import { type FormEvent, useCallback, useState } from "react";

import { ErrorNotice } from "./data";
import { useMutation } from "./hooks";
import { Button, Notice } from "./index";
import { OtpResendRow, useOtpResend } from "./otp-resend";

const CODE = /^\d{6}$/;

export interface StepUpFormProps {
  verify: (code: string) => Promise<unknown>;
  onVerified: () => void;
  onCancel: () => void;
  onResend?: (() => Promise<{ code?: string | null | undefined } | void>) | undefined;
  shownCode?: string | null | undefined;
}

/** Asks for a fresh 6-digit code emailed to the user; the API keeps the step-up on the session for a few minutes. */
export function StepUpForm({ verify, onVerified, onCancel, onResend, shownCode }: StepUpFormProps) {
  const [code, setCode] = useState("");
  const [invalid, setInvalid] = useState(false);
  const [resent, setResent] = useState(false);
  const [resentCode, setResentCode] = useState<string | null>(null);
  const resendTimer = useOtpResend(Boolean(onResend));

  const mutation = useMutation(verify);
  const resendAction = useCallback(async () => {
    if (!onResend) {
      return;
    }
    try {
      const sent = await onResend();
      if (sent && typeof sent === "object" && "code" in sent) {
        setResentCode(sent.code ?? null);
      }
      setResent(true);
      resendTimer.start();
    } catch (caught) {
      resendTimer.syncFromError(caught);
      throw caught;
    }
  }, [onResend, resendTimer]);
  const resendMutation = useMutation(resendAction);

  const displayedCode = resentCode ?? shownCode ?? null;
  const busy = mutation.pending || resendMutation.pending;

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!CODE.test(code)) {
      setInvalid(true);

      return;
    }
    const result = await mutation.run(code);
    setCode("");
    if (result.ok) {
      onVerified();
    }
  };

  return (
    <form className="stack" noValidate onSubmit={(event) => void submit(event)}>
      <Notice tone="warning">
        This action needs a fresh check. Enter the 6-digit code we emailed to you.
      </Notice>
      {displayedCode ? <Notice>Your code: {displayedCode}</Notice> : null}
      {resent ? <Notice>A new code was sent to your email.</Notice> : null}
      <label>
        Code from your email
        <input
          className="otp-code-input"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          placeholder="000000"
          required
          value={code}
          onChange={(event) => {
            setCode(event.target.value.replace(/\D/g, "").slice(0, 6));
            setInvalid(false);
          }}
        />
      </label>
      {onResend ? (
        <OtpResendRow
          secondsLeft={resendTimer.secondsLeft}
          serverTimeText={resendTimer.serverTimeText}
          pending={resendMutation.pending}
          disabled={busy}
          onResend={() => {
            mutation.reset();
            void resendMutation.run(undefined);
          }}
        />
      ) : null}
      {invalid ? <Notice tone="error">Enter the 6 digits from your email.</Notice> : null}
      {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
      {resendMutation.error ? <ErrorNotice error={resendMutation.error} /> : null}
      <div className="form-actions">
        <Button className="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy}>
          {mutation.pending ? "Checking…" : "Verify and continue"}
        </Button>
      </div>
    </form>
  );
}
