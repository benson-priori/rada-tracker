export const TRANSFER_STATUSES = [
  "started",
  "accepted",
  "confirmed",
  "completed",
  "cancelled",
] as const;

export type TransferStatus = (typeof TRANSFER_STATUSES)[number];

export interface TransferState {
  status: TransferStatus;
  expired: boolean;
}

const WORDS: Record<TransferStatus, string> = {
  started: "Waiting for the new owner and the Rada office",
  accepted: "New owner accepted, waiting for the Rada office",
  confirmed: "Rada office confirmed, waiting for the new owner",
  completed: "Done",
  cancelled: "Cancelled",
};

/** Plain words for a transfer's state. An expired transfer reads as expired whatever step it reached. */
export function transferStatusWords(transfer: TransferState): string {
  return transfer.expired ? "Expired" : WORDS[transfer.status];
}

/** Closed transfers are history: nothing more happens to them, and the owner may start another. */
export function transferIsClosed(transfer: TransferState): boolean {
  return transfer.expired || transfer.status === "completed" || transfer.status === "cancelled";
}

export function transferIsOpen(transfer: TransferState): boolean {
  return !transferIsClosed(transfer);
}
