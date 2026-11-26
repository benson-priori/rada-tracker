"use client";

import { ApiError } from "@rada/api-client";
import { normaliseEmail, OtpSentSchema, VerificationCode } from "@rada/contracts";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { z } from "zod";

import { readableError, useMutation } from "./hooks";
import { Button, Notice } from "./index";
import { browserClient } from "./session";

const RESEND_COOLDOWN_SECONDS = 30;
const CODE_PATTERN = /^\d{6}$/;

function formatCountdown(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0");
  const remainder = (seconds % 60).toString().padStart(2, "0");

  return `${minutes}:${remainder}`;
}

function useLoginFlow(mode: "owner" | "office", complete: () => Promise<void>) {
  const [stage, setStage] = useState<"identity" | "code">("identity");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [shownCode, setShownCode] = useState<string | null>(null);
  const [resent, setResent] = useState(false);
  const [resendSeconds, setResendSeconds] = useState(0);

  useEffect(() => {
    if (stage !== "code" || resendSeconds <= 0) {
      return;
    }
    const timer = setInterval(() => {
      setResendSeconds((current) => (current > 1 ? current - 1 : 0));
    }, 1000);

    return () => clearInterval(timer);
  }, [stage, resendSeconds]);

  const submit = useCallback(async () => {
    const client = browserClient("/api");
    if (stage === "identity") {
      const normalised = normaliseEmail(email);
      if (!normalised) {
        throw new ApiError(400, "email_invalid");
      }
      if (mode === "owner") {
        const sent = await client.request("/auth/otp/send", OtpSentSchema, {
          method: "POST",
          body: {
            email: normalised,
          },
        });
        setEmail(normalised);
        setShownCode(sent.code ?? null);
        setCode(sent.code ?? "");
        setResent(false);
        setResendSeconds(RESEND_COOLDOWN_SECONDS);
      } else {
        const started = await client.request(
          "/auth/staff/login",
          z.object({
            totp_required: z.boolean(),
            code: VerificationCode.nullable().optional(),
          }),
          {
            method: "POST",
            body: {
              email: normalised,
              password,
            },
          },
        );
        setEmail(normalised);
        setPassword("");
        if (!started.totp_required) {
          await complete();

          return;
        }
        setShownCode(started.code ?? null);
        setCode(started.code ?? "");
        setResent(false);
      }
      setStage("code");

      return;
    }
    if (!CODE_PATTERN.test(code)) {
      throw new ApiError(400, "invalid_code");
    }
    await client.request(
      mode === "owner" ? "/auth/otp/verify" : "/auth/staff/totp",
      z.object({
        authenticated: z.literal(true),
      }),
      {
        method: "POST",
        body:
          mode === "owner"
            ? {
                email,
                code,
              }
            : {
                code,
              },
      },
    );
    setCode("");
    setShownCode(null);
    setResent(false);
    await complete();
  }, [mode, stage, email, password, code, complete]);

  const resendAction = useCallback(async () => {
    const client = browserClient("/api");
    const sent = await client.request("/auth/otp/send", OtpSentSchema, {
      method: "POST",
      body: {
        email,
      },
    });
    setShownCode(sent.code ?? null);
    setCode(sent.code ?? "");
    setResent(true);
    setResendSeconds(RESEND_COOLDOWN_SECONDS);
  }, [email]);

  const mutation = useMutation(submit);
  const resendMutation = useMutation(resendAction);

  const restart = () => {
    if (mutation.pending || resendMutation.pending) {
      return;
    }
    setStage("identity");
    setPassword("");
    setCode("");
    setShownCode(null);
    setResent(false);
    setResendSeconds(0);
    mutation.reset();
    resendMutation.reset();
  };

  return {
    stage,
    email,
    setEmail,
    password,
    setPassword,
    code,
    setCode,
    shownCode,
    resent,
    resendSeconds,
    mutation,
    resendMutation,
    restart,
  };
}

export function LoginCard({
  mode,
  onComplete,
  demo = false,
}: {
  mode: "owner" | "office";
  onComplete: () => Promise<void>;
  demo?: boolean;
}) {
  const flow = useLoginFlow(mode, onComplete);
  const busy = flow.mutation.pending || flow.resendMutation.pending;
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void flow.mutation.run(undefined);
  };
  const resend = () => {
    flow.mutation.reset();
    void flow.resendMutation.run(undefined);
  };

  return (
    <main className="auth-layout">
      <section className="auth-story">
        <a className="rada-brand" href="/">
          <i aria-hidden="true" />
          rada<span>{mode === "office" ? "Office" : "for your fleet"}</span>
        </a>
        <div>
          <span className="eyebrow">EVERY TRIP. EVERY SHILLING.</span>
          <h1>
            Stay close to
            <br />
            your business.
          </h1>
          <p>
            Know where your vehicles are, see the trips they make, and keep every day’s takings in
            view.
          </p>
        </div>
        <div className="auth-story-foot">
          <span className="status-dot" />
          Built for the way your fleet works.
        </div>
      </section>
      <section className="auth-form-wrap">
        <form className="auth-card" noValidate onSubmit={submit}>
          <span className="eyebrow">{mode === "office" ? "RADA OFFICE" : "WELCOME TO RADA"}</span>
          <h2>{flow.stage === "code" ? "One more check." : "Welcome back."}</h2>
          <p>
            {flow.stage === "code"
              ? mode === "owner"
                ? `If ${flow.email} is registered, we sent it a six digit code by email.`
                : `Enter the six digit code sent to ${flow.email}.`
              : mode === "owner"
                ? "Sign in with the email address registered to your account."
                : "Sign in with your staff account. We will email a six digit verification code."}
          </p>
          {demo ? (
            <>
              <Notice>Sample data mode</Notice>
              <Button className="wide" onClick={() => void onComplete()}>
                Open sample {mode === "office" ? "office" : "fleet"} →
              </Button>
            </>
          ) : (
            <>
              {flow.stage === "identity" ? (
                mode === "owner" ? (
                  <label>
                    Email address
                    <input
                      type="email"
                      inputMode="email"
                      autoComplete="email"
                      required
                      maxLength={254}
                      value={flow.email}
                      onChange={(event) => flow.setEmail(event.target.value)}
                      placeholder="you@example.com"
                    />
                  </label>
                ) : (
                  <>
                    <label>
                      Staff email
                      <input
                        type="email"
                        autoComplete="username"
                        required
                        maxLength={254}
                        value={flow.email}
                        onChange={(event) => flow.setEmail(event.target.value)}
                      />
                    </label>
                    <label>
                      Password
                      <input
                        type="password"
                        autoComplete="current-password"
                        required
                        maxLength={128}
                        value={flow.password}
                        onChange={(event) => flow.setPassword(event.target.value)}
                      />
                    </label>
                  </>
                )
              ) : (
                <>
                  {flow.shownCode ? <Notice>Your code: {flow.shownCode}</Notice> : null}
                  {flow.resent ? <Notice>A new code was sent to your email.</Notice> : null}
                  <label>
                    Six digit code
                    <input
                      className="otp-code-input"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      pattern="[0-9]{6}"
                      maxLength={6}
                      placeholder="000000"
                      required
                      value={flow.code}
                      onChange={(event) =>
                        flow.setCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                      }
                    />
                  </label>
                  {mode === "owner" ? (
                    <div className="otp-resend-row">
                      {flow.resendSeconds > 0 ? (
                        <span className="muted">
                          Didn’t receive a code? Resend in {formatCountdown(flow.resendSeconds)}
                        </span>
                      ) : (
                        <>
                          <span className="muted">Didn’t receive a code?</span>
                          <button
                            type="button"
                            className="text-button"
                            disabled={busy}
                            onClick={resend}
                          >
                            {flow.resendMutation.pending ? "Sending…" : "Resend code"}
                          </button>
                        </>
                      )}
                    </div>
                  ) : null}
                </>
              )}
              {flow.mutation.error ? (
                <Notice tone="error">{readableError(flow.mutation.error).message}</Notice>
              ) : null}
              {flow.resendMutation.error ? (
                <Notice tone="error">{readableError(flow.resendMutation.error).message}</Notice>
              ) : null}
              <Button className="wide" type="submit" disabled={busy}>
                {flow.mutation.pending
                  ? "Please wait…"
                  : flow.stage === "identity"
                    ? mode === "owner"
                      ? "Send code →"
                      : "Continue →"
                    : "Sign in →"}
              </Button>
              {flow.stage === "code" ? (
                <Button className="ghost wide" disabled={busy} onClick={flow.restart}>
                  {mode === "owner" ? "Change email" : "Start again"}
                </Button>
              ) : null}
            </>
          )}
          <p className="fine-print">
            Account access and verification are managed by Rada. Never share a sign-in code.
          </p>
        </form>
      </section>
    </main>
  );
}
