import type { PhoneApprovals } from "@rada/identity";

/** How many technicians' phones wait for approval. The menu count, the alert and the approvals panel share it, so a
 *  decision in the panel updates the other two at once. */
export interface WaitingPhones {
  total(this: void): number;
  subscribe(this: void, listener: () => void): () => void;
  refresh(this: void, signal?: AbortSignal): Promise<void>;
}

export function createWaitingPhones(phones: Pick<PhoneApprovals, "pendingCount">): WaitingPhones {
  let total = 0;
  const listeners = new Set<() => void>();

  return {
    total: () => total,
    subscribe: (listener) => {
      listeners.add(listener);

      return () => {
        listeners.delete(listener);
      };
    },
    refresh: async (signal) => {
      const next = await phones.pendingCount(signal);
      if (next !== total) {
        total = next;
        for (const listener of listeners) {
          listener();
        }
      }
    },
  };
}

/** The alert above every office page but the one holding the panel. */
export function waitingAlert(total: number) {
  return {
    text:
      total === 1
        ? "1 technician phone is waiting for approval. The technician cannot sign in on it until you approve it."
        : `${total} technician phones are waiting for approval. The technicians cannot sign in on them until you approve them.`,
    href: "/technicians",
    action: total === 1 ? "Review it" : "Review them",
  };
}
