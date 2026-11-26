"use client";

import { ErrorNotice, StepUpForm, useMutation } from "@rada/ui-web/client";
import { useEffect, useRef, useState } from "react";

import type { OfficeServices } from "../services";

/** Shown when the API asks staff for a fresh check: emails a 6-digit code to the signed-in staff member once, then
 * verifies it. An account the API shows codes to also gets the code on screen. */
export function OfficeStepUp({
  services,
  onVerified,
  onCancel,
}: {
  services: OfficeServices;
  onVerified: () => void;
  onCancel: () => void;
}) {
  const [shownCode, setShownCode] = useState<string | null>(null);
  const sentOnce = useRef(false);
  const send = useMutation(services.identity.stepUpSend);
  const { run } = send;

  useEffect(() => {
    if (sentOnce.current) {
      return;
    }
    sentOnce.current = true;
    void run(undefined).then((result) => {
      if (result.ok) {
        setShownCode(result.value.code ?? null);
      }
    });
  }, [run]);

  return (
    <>
      {send.error ? <ErrorNotice error={send.error} /> : null}
      <StepUpForm
        verify={(code) => services.identity.stepUp("email_code", code)}
        shownCode={shownCode}
        onResend={async () => {
          const sent = await services.identity.stepUpSend();
          setShownCode(sent.code ?? null);

          return { code: sent.code ?? null };
        }}
        onVerified={onVerified}
        onCancel={onCancel}
      />
    </>
  );
}
