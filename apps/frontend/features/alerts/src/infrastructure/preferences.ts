import type { ApiTransport } from "@rada/api-client";
import {
  type AlertPreferencesIn,
  AlertPreferencesInSchema,
  AlertPreferencesOutSchema,
  operationPath,
} from "@rada/contracts";

/** The caller's own alert switches; the API takes no user or fleet in the path, so a member only reaches their own. */
export function createAlertPreferences(http: ApiTransport) {
  return {
    get: (signal?: AbortSignal) =>
      http.request(
        operationPath("alertPreferences"),
        AlertPreferencesOutSchema,
        signal ? { signal } : {},
      ),
    set: (preferences: AlertPreferencesIn) =>
      http.request(operationPath("setAlertPreferences"), AlertPreferencesOutSchema, {
        method: "PUT",
        body: AlertPreferencesInSchema.parse(preferences),
      }),
  };
}

export type AlertPreferencesStore = ReturnType<typeof createAlertPreferences>;
