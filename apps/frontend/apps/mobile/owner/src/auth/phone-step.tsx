import { normaliseKenyanPhone } from "@rada/contracts";
import { useState } from "react";

import { Body, Heading, PhoneField, PrimaryButton, Problem } from "./ui";

export const PHONE_HINT = "Enter a Kenyan mobile number, such as 0712 345 678.";

/** The number stays exactly as typed; it is turned into +254… only when the owner continues. */
export function PhoneStep({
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
  onSubmit: (phone: string) => void;
}) {
  const [typed, setTyped] = useState(initial);
  const [problem, setProblem] = useState<string | null>(null);
  const submit = () => {
    const phone = normaliseKenyanPhone(typed);
    if (!phone) {
      setProblem(PHONE_HINT);

      return;
    }
    setProblem(null);
    onSubmit(phone);
  };

  return (
    <>
      <Heading>{title}</Heading>
      <Body>{body}</Body>
      <PhoneField value={typed} onChange={setTyped} onSubmit={submit} />
      <Problem error={problem ?? error} />
      <PrimaryButton
        label={busy ? "Please wait…" : submitLabel}
        disabled={busy || typed.trim() === ""}
        onPress={submit}
      />
    </>
  );
}
