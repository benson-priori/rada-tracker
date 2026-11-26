"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";

import { ErrorNotice } from "./data";
import { useMutation } from "./hooks";
import { Button, Notice } from "./index";

const CODE = /^\d{6}$/;
const RESEND_COOLDOWN_SECONDS = 30;

function formatCountdown(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0");
  const remainder = (seconds % 60).toString().padStart(2, "0");

  return `${minutes}:${remainder}`;
}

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
  const [resendSeconds, setResendSeconds] = useState(onResend ? RESEND_COOLDOWN_SECONDS : 0);

  useEffect(() => {
    if (!onResend || resendSeconds <= 0) {
      return;
    }
    const timer = setInterval(() => {
      setResendSeconds((current) => (current > 1 ? current - 1 : 0));
    }, 1000);

    return () => clearInterval(timer);
  }, [onResend, resendSeconds]);

  const mutation = useMutation(verify);
  const resendAction = useCallback(async () => {
    if (!onResend) {
      return;
    }
    const sent = await onResend();
    if (sent && typeof sent === "object" && "code" in sent) {
      setResentCode(sent.code ?? null);
    }
    setResent(true);
    setResendSeconds(RESEND_COOLDOWN_SECONDS);
  }, [onResend]);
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
        <div className="otp-resend-row">
          {resendSeconds > 0 ? (
            <span className="muted">
              Didn’t receive a code? Resend in {formatCountdown(resendSeconds)}
            </span>
          ) : (
            <>
              <span className="muted">Didn’t receive a code?</span>
              <button
                type="button"
                className="text-button"
                disabled={busy}
                onClick={() => {
                  mutation.reset();
                  void resendMutation.run(undefined);
                }}
              >
                {resendMutation.pending ? "Sending…" : "Resend code"}
              </button>
            </>
          )}
        </div>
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
