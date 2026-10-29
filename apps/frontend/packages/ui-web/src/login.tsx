"use client";

import { type FormEvent, useCallback, useState } from "react";
import { z } from "zod";

import { readableError, useMutation } from "./hooks";
import { Button, Notice } from "./index";
import { browserClient } from "./session";

function useLoginFlow(mode: "owner" | "office", complete: () => Promise<void>) {
  const [stage, setStage] = useState<"identity" | "code">("identity");
  const [phone, setPhone] = useState("+254");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const submit = useCallback(async () => {
    const client = browserClient("/api");
    if (stage === "identity") {
      if (mode === "owner") {
        await client.request(
          "/auth/otp/send",
          z.object({
            status: z.literal("sent_if_registered"),
          }),
          {
            method: "POST",
            body: {
              phone,
            },
          },
        );
      } else {
        await client.request(
          "/auth/staff/login",
          z.object({
            totp_required: z.literal(true),
          }),
          {
            method: "POST",
            body: {
              email,
              password,
            },
          },
        );
        setPassword("");
      }
      setStage("code");

      return;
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
                phone,
                code,
              }
            : {
                code,
              },
      },
    );
    setCode("");
    await complete();
  }, [mode, stage, phone, email, password, code, complete]);
  const mutation = useMutation(submit);
  const restart = () => {
    if (mutation.pending) {
      return;
    }
    setStage("identity");
    setPassword("");
    setCode("");
    mutation.reset();
  };

  return {
    stage,
    phone,
    setPhone,
    email,
    setEmail,
    password,
    setPassword,
    code,
    setCode,
    mutation,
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
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void flow.mutation.run(undefined);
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
        <form className="auth-card" onSubmit={submit}>
          <span className="eyebrow">{mode === "office" ? "RADA OFFICE" : "WELCOME TO RADA"}</span>
          <h2>{flow.stage === "code" ? "One more check." : "Welcome back."}</h2>
          <p>
            {flow.stage === "code"
              ? mode === "owner"
                ? "If this number is registered, enter the six digit SMS code."
                : "Enter the code from your authenticator app."
              : mode === "owner"
                ? "Sign in with the phone number registered to your account."
                : "Sign in with your staff account. Your authenticator is required."}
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
                    Phone number
                    <input
                      type="tel"
                      autoComplete="tel"
                      required
                      pattern="\+[1-9][0-9]{7,14}"
                      maxLength={16}
                      value={flow.phone}
                      onChange={(event) => flow.setPhone(event.target.value)}
                      placeholder="+254712345678"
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
                <label>
                  Six digit code
                  <input
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    pattern="[0-9]{6}"
                    maxLength={6}
                    required
                    value={flow.code}
                    onChange={(event) => flow.setCode(event.target.value.replace(/\D/g, ""))}
                  />
                </label>
              )}
              {flow.mutation.error ? (
                <Notice tone="error">{readableError(flow.mutation.error).message}</Notice>
              ) : null}
              <Button className="wide" type="submit" disabled={flow.mutation.pending}>
                {flow.mutation.pending
                  ? "Please wait…"
                  : flow.stage === "identity"
                    ? mode === "owner"
                      ? "Send code →"
                      : "Continue →"
                    : "Sign in →"}
              </Button>
              {flow.stage === "code" ? (
                <Button
                  className="ghost wide"
                  disabled={flow.mutation.pending}
                  onClick={flow.restart}
                >
                  Start again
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
