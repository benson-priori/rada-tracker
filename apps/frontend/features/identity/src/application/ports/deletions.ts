import type { DeletionCursor, DeletionDecisionOut, DeletionQueue } from "@rada/contracts";

/** People who asked to have their account deleted wait here until the office completes or declines the request. */
export interface DeletionQueueGateway {
  /** Open requests, oldest first, one page after `after`. `customers_view`. */
  list(this: void, after: DeletionCursor | null, signal?: AbortSignal): Promise<DeletionQueue>;
  /** `customers_edit` and a fresh step-up. Erases the person's details, disables the account and signs them out.
   *  The active owner of a tenant that still has other members answers `409 sole_owner`. */
  complete(this: void, requestId: string): Promise<DeletionDecisionOut>;
  /** `customers_edit` and a fresh step-up. Ends the request with the reason; the account is kept. */
  decline(this: void, requestId: string, reason: string): Promise<DeletionDecisionOut>;
}
