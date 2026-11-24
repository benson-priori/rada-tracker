import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  RevertInSchema,
  WordingHistoryOutSchema,
  WordingInSchema,
  WordingOutSchema,
  WordingsOutSchema,
} from "@rada/contracts";

const HISTORY_PAGE = 20;

/** The words of every SMS Rada sends. The API checks `platform_settings` on every call and a step-up on both
 * writes; a write over a version someone else replaced answers 409 `stale_version`. */
export function createSmsWordings(http: ApiTransport) {
  return {
    list: (signal?: AbortSignal) =>
      http.request(operationPath("smsWordings"), WordingsOutSchema, signal ? { signal } : {}),
    history: (wordingKey: string, before: number | null, signal?: AbortSignal) =>
      http.request(operationPath("smsWordingHistory", { wordingKey }), WordingHistoryOutSchema, {
        query: { limit: HISTORY_PAGE, ...(before === null ? {} : { before }) },
        ...(signal ? { signal } : {}),
      }),
    save: (wordingKey: string, text: string, version: number) =>
      http.request(operationPath("smsWordingSet", { wordingKey }), WordingOutSchema, {
        method: "PUT",
        body: WordingInSchema.parse({ text, version }),
      }),
    revert: (wordingKey: string, version: number) =>
      http.request(operationPath("smsWordingRevert", { wordingKey }), WordingOutSchema, {
        method: "POST",
        body: RevertInSchema.parse({ version }),
      }),
  };
}

export type SmsWordings = ReturnType<typeof createSmsWordings>;
