import { type ApiTransport } from "@rada/api-client";
import {
  type DeletionRequest,
  DeletionRequestInSchema,
  type DeletionRequestOpened,
  DeletionRequestOpenedSchema,
  MyDeletionRequestSchema,
} from "@rada/contracts";

const DELETION_PATH = "/me/deletion-request";
const DAY_MS = 24 * 60 * 60 * 1000;

export interface AccountDeletion {
  current(): Promise<DeletionRequest | null>;
  request(reason?: string): Promise<DeletionRequestOpened>;
}

export function deletionBody(reason?: string) {
  const trimmed = reason?.trim();

  return DeletionRequestInSchema.parse(trimmed ? { reason: trimmed } : {});
}

export function createAccountDeletion(http: ApiTransport): AccountDeletion {
  return {
    async current() {
      return (await http.request(DELETION_PATH, MyDeletionRequestSchema)).request;
    },
    request(reason) {
      return http.request(DELETION_PATH, DeletionRequestOpenedSchema, {
        method: "POST",
        body: deletionBody(reason),
      });
    },
  };
}

export function createDemoAccountDeletion(now: () => Date = () => new Date()): AccountDeletion {
  let open: DeletionRequest | null = null;

  return {
    async current() {
      return open;
    },
    async request(reason) {
      if (open) {
        return { request: open, created: false };
      }
      const requested = now();
      open = {
        id: "00000000-0000-4000-8000-00000000de1e",
        status: "open",
        reason: deletionBody(reason).reason ?? null,
        requested_at: requested.toISOString(),
        due_by: new Date(requested.getTime() + 30 * DAY_MS).toISOString(),
      };

      return { request: open, created: true };
    },
  };
}

export async function requestAfterStepUp(
  stepUp: () => Promise<void>,
  deletion: AccountDeletion,
  reason?: string,
) {
  await stepUp();

  return deletion.request(reason);
}
