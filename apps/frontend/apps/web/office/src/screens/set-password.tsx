"use client";

import { PasswordLinkOutSchema } from "@rada/contracts";
import { Button, Notice, Spinner } from "@rada/ui-web";
import { browserClient, ErrorNotice, useMutation } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { z } from "zod";

const TOKEN = /^rada_pl_[A-Za-z0-9_-]{43}$/;
const MIN_LENGTH = 12;

type Holder = z.infer<typeof PasswordLinkOutSchema>;

/** The token rides in the fragment, which the browser never sends; it leaves the address bar and history at once. */
function takeToken(): string | null {
  const token = window.location.hash.slice(1);
  window.history.replaceState(null, "", window.location.pathname);

  return TOKEN.test(token) ? token : null;
}

export function passwordProblem(password: string, again: string): string | null {
  if (password.length < MIN_LENGTH) {
    return `Choose a password of at least ${MIN_LENGTH} characters.`;
  }
  if (password !== again) {
    return "The two passwords differ.";
  }

  return null;
}

export default function SetPassword() {
  const taken = useRef(false);
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [holder, setHolder] = useState<Holder | null>(null);
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const check = useMutation(
    useCallback(
      (value: string) =>
        browserClient("/api").request("/auth/staff/password-link/check", PasswordLinkOutSchema, {
          method: "POST",
          body: { token: value },
        }),
      [],
    ),
  );
  const redeem = useMutation(
    useCallback(
      (input: { token: string; password: string }) =>
        browserClient("/api").request(
          "/auth/staff/password-link/redeem",
          z.object({ password_set: z.literal(true) }),
          { method: "POST", body: input },
        ),
      [],
    ),
  );
  const { run: runCheck } = check;
  useEffect(() => {
    if (taken.current) {
      return;
    }
    taken.current = true;
    const value = takeToken();
    setToken(value);
    if (value) {
      void runCheck(value).then((result) => {
        if (result.ok) {
          setHolder(result.value);
        }
      });
    }
  }, [runCheck]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = passwordProblem(password, again);
    setProblem(found);
    if (found || !token) {
      return;
    }
    const result = await redeem.run({ token, password });
    if (result.ok) {
      setPassword("");
      setAgain("");
      setDone(true);
    }
  };

  return (
    <main className="auth-layout">
      <section className="auth-form-wrap">
        <form className="auth-card" noValidate onSubmit={(event) => void submit(event)}>
          <span className="eyebrow">RADA OFFICE</span>
          <h2>{done ? "Your password is set." : "Choose your password."}</h2>
          {token === undefined || check.pending ? <Spinner label="Checking your link" /> : null}
          {token === null ? (
            <Notice tone="error">
              Open the link from your email again. For your safety this page forgets the link once
              it has read it.
            </Notice>
          ) : null}
          {check.error ? <ErrorNotice error={check.error} /> : null}
          {done ? (
            <>
              <Notice tone="info">
                Sign in with your email, this password and the code we email you each time.
              </Notice>
              <Button className="wide" onClick={() => window.location.assign("/")}>
                Go to sign in
              </Button>
            </>
          ) : null}
          {holder && !done ? (
            <fieldset disabled={redeem.pending}>
              <label>
                Email
                <input type="email" autoComplete="username" value={holder.email} readOnly />
              </label>
              <label>
                New password
                <input
                  type="password"
                  autoComplete="new-password"
                  minLength={MIN_LENGTH}
                  maxLength={128}
                  value={password}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    setProblem(null);
                  }}
                />
              </label>
              <label>
                The same again
                <input
                  type="password"
                  autoComplete="new-password"
                  maxLength={128}
                  value={again}
                  onChange={(event) => {
                    setAgain(event.target.value);
                    setProblem(null);
                  }}
                />
              </label>
              <p className="muted">
                At least {MIN_LENGTH} characters, without your email name. A password found in a
                known data breach is refused. This link works once.
              </p>
              {problem ? <Notice tone="error">{problem}</Notice> : null}
              {redeem.error ? <ErrorNotice error={redeem.error} /> : null}
              <Button type="submit" className="wide" disabled={redeem.pending}>
                {redeem.pending ? "Saving…" : "Set password"}
              </Button>
            </fieldset>
          ) : null}
        </form>
      </section>
    </main>
  );
}
