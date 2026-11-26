"use client";

import { ApiError } from "@rada/api-client";
import { StepUpForm } from "@rada/ui-web/client";

import type { OwnerServices } from "../services";

export const stepUpRequired = (error: unknown) =>
  error instanceof ApiError && error.code === "step_up_required";

const shownCodes = new WeakMap<OwnerServices, string>();

/** Runs `perform`; when the API asks for a fresh check, emails the owner a code before passing the refusal on, so
 * the screen can show `SmsStepUp` and then retry. An account the API shows codes to gets the code on screen too. */
export function textingCode<I, R>(services: OwnerServices, perform: (input: I) => Promise<R>) {
  return async (input: I): Promise<R> => {
    try {
      return await perform(input);
    } catch (error) {
      if (stepUpRequired(error)) {
        shownCodes.delete(services);
        const sent = await services.identity.stepUpSend();
        if (sent.code) {
          shownCodes.set(services, sent.code);
        }
      }
      throw error;
    }
  };
}

export function SmsStepUp({
  services,
  onVerified,
  onCancel,
}: {
  services: OwnerServices;
  onVerified: () => void;
  onCancel: () => void;
}) {
  const shownCode = shownCodes.get(services) ?? null;

  return (
    <StepUpForm
      verify={(code) => services.identity.stepUp("email_code", code)}
      shownCode={shownCode}
      onResend={async () => {
        const sent = await services.identity.stepUpSend();
        if (sent.code) {
          shownCodes.set(services, sent.code);
        }

        return { code: sent.code ?? null };
      }}
      onVerified={() => {
        shownCodes.delete(services);
        onVerified();
      }}
      onCancel={onCancel}
    />
  );
}
