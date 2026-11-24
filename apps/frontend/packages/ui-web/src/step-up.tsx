"use client";

import { type FormEvent, useState } from "react";

import { ErrorNotice } from "./data";
import { useMutation } from "./hooks";
import { Button, Notice } from "./index";

const CODE = /^\d{6}$/;

/** Asks for a fresh code, from the authenticator app or texted to the user's phone; the API keeps the step-up on
 * the session for a few minutes. */
export function StepUpForm({
  verify,
  onVerified,
  onCancel,
  channel = "totp",
}: {
  verify: (code: string) => Promise<unknown>;
  onVerified: () => void;
  onCancel: () => void;
  channel?: "totp" | "sms";
}) {
  const [code, setCode] = useState("");
  const [invalid, setInvalid] = useState(false);
  const mutation = useMutation(verify);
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
        {channel === "sms"
          ? "This action needs a fresh check. Enter the 6-digit code we texted to your phone."
          : "This action needs a fresh check. Enter the 6-digit code from your authenticator app."}
      </Notice>
      <label>
        {channel === "sms" ? "Code from the SMS" : "Authenticator code"}
        <input
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          required
          value={code}
          onChange={(event) => {
            setCode(event.target.value.trim());
            setInvalid(false);
          }}
        />
      </label>
      {invalid ? (
        <Notice tone="error">
          {channel === "sms"
            ? "Enter the 6 digits from the SMS."
            : "Enter the 6 digits shown in the app."}
        </Notice>
      ) : null}
      {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
      <div className="form-actions">
        <Button className="ghost" onClick={onCancel} disabled={mutation.pending}>
          Cancel
        </Button>
        <Button type="submit" disabled={mutation.pending}>
          {mutation.pending ? "Checking…" : "Verify and continue"}
        </Button>
      </div>
    </form>
  );
}
