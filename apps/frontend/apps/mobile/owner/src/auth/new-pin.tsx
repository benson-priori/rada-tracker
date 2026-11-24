import { isEasyPin } from "@rada/contracts";
import { useState } from "react";

import { NEW_PIN_PROBLEMS, newPinProblem, PIN_LENGTH, pressPinKey } from "./rules";
import { Body, Heading, PinPad, Problem } from "./ui";

/** A new PIN entered twice. Easy PINs and a mismatch start the second entry again with the reason shown. */
export function NewPin({
  title,
  busy,
  onChosen,
}: {
  title: string;
  busy: boolean;
  onChosen: (pin: string) => void;
}) {
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const onKey = (key: string) => {
    if (key === "glance") {
      return;
    }
    if (!confirming) {
      const next = pressPinKey(first, key);
      setFirst(next);
      if (next.length === PIN_LENGTH) {
        const reason = newPinProblem(next, next, isEasyPin);
        if (reason) {
          setProblem(NEW_PIN_PROBLEMS[reason]);
          setFirst("");
        } else {
          setProblem(null);
          setConfirming(true);
        }
      }

      return;
    }
    const next = pressPinKey(second, key);
    setSecond(next);
    if (next.length === PIN_LENGTH) {
      const reason = newPinProblem(first, next, isEasyPin);
      if (reason) {
        setProblem(NEW_PIN_PROBLEMS[reason]);
        setFirst("");
        setSecond("");
        setConfirming(false);
      } else {
        onChosen(next);
      }
    }
  };

  return (
    <>
      <Heading>{confirming ? "Enter it again" : title}</Heading>
      <Body>
        {confirming
          ? "Enter the same four digits to confirm."
          : "Four digits. Avoid repeats like 0000, runs like 1234 and years."}
      </Body>
      <PinPad
        value={confirming ? second : first}
        onKey={onKey}
        glanceLabel={null}
        disabled={busy}
      />
      <Problem error={problem} />
    </>
  );
}
