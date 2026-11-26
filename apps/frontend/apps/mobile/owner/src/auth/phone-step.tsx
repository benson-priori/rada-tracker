import { normaliseEmail } from "@rada/contracts";
import { useState } from "react";

import { Body, EmailField, Heading, PrimaryButton, Problem } from "./ui";

export const EMAIL_HINT = "Enter a valid email address, such as you@example.com.";

/** The address stays exactly as typed; it is trimmed and lowercased only when the owner continues. */
export function EmailStep({
  title,
  body,
  initial,
  busy,
  error,
  submitLabel,
  onSubmit,
}: {
  title: string;
  body: string;
  initial: string;
  busy: boolean;
  error: unknown;
  submitLabel: string;
  onSubmit: (email: string) => void;
}) {
  const [typed, setTyped] = useState(initial);
  const [problem, setProblem] = useState<string | null>(null);
  const submit = () => {
    const email = normaliseEmail(typed);
    if (!email) {
      setProblem(EMAIL_HINT);

      return;
    }
    setProblem(null);
    onSubmit(email);
  };

  return (
    <>
      <Heading>{title}</Heading>
      <Body>{body}</Body>
      <EmailField value={typed} onChange={setTyped} onSubmit={submit} />
      <Problem error={problem ?? error} />
      <PrimaryButton
        label={busy ? "Please wait…" : submitLabel}
        disabled={busy || typed.trim() === ""}
        onPress={submit}
      />
    </>
  );
}
