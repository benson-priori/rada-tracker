import type { ApiTransport } from "@rada/api-client";
import {
  type AlertRulesIn,
  AlertRulesInSchema,
  AlertRulesOutSchema,
  operationPath,
} from "@rada/contracts";

/** The thresholds of the alert rules, for staff with `platform_settings`. A change names every threshold, needs a
 * step-up and is made over the version read: a newer version answers 409 `rules_stale`, a value out of range 400
 * `rules_invalid`. The worker reads them on its next run. */
export function createAlertRules(http: ApiTransport) {
  return {
    get: (signal?: AbortSignal) =>
      http.request(operationPath("alertRules"), AlertRulesOutSchema, signal ? { signal } : {}),
    set: (change: AlertRulesIn) =>
      http.request(operationPath("setAlertRules"), AlertRulesOutSchema, {
        method: "PUT",
        body: AlertRulesInSchema.parse(change),
      }),
  };
}

export type AlertRules = ReturnType<typeof createAlertRules>;
