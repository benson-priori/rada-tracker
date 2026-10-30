"use client";

import { ApiError } from "@rada/api-client";
import { StepUpForm } from "@rada/ui-web/client";

import type { OwnerServices } from "../services";

export const stepUpRequired = (error: unknown) =>
  error instanceof ApiError && error.code === "step_up_required";

/** Runs `perform`; when the API asks for a fresh check, texts the owner a code before passing the refusal on, so
 * the screen can show `SmsStepUp` and then retry. */
export function textingCode<I, R>(services: OwnerServices, perform: (input: I) => Promise<R>) {
  return async (input: I): Promise<R> => {
    try {
      return await perform(input);
    } catch (error) {
      if (stepUpRequired(error)) {
        await services.identity.stepUpSend();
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
  return (
    <StepUpForm
      channel="sms"
      verify={(code) => services.identity.stepUp("sms_code", code)}
      onVerified={onVerified}
      onCancel={onCancel}
    />
  );
}
