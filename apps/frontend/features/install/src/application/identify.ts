import type { IdentifyOut, IdentifyReplyOut } from "@rada/contracts";

import { IDENTIFY_POLL_DELAYS_MS, identifySettled } from "../domain/live";

export interface IdentifyPort {
  identify(jobId: string): Promise<IdentifyOut>;
  identifyReply(jobId: string, commandId: number, signal?: AbortSignal): Promise<IdentifyReplyOut>;
}

export type IdentifyOutcome = {
  commandId: number;
  reply: IdentifyReplyOut | null;
  settled: boolean;
};

function cancelled(): Error {
  return Object.assign(new Error("Cancelled"), { name: "AbortError" });
}

export function abortableWait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(cancelled());

      return;
    }
    const stop = () => {
      clearTimeout(timer);
      reject(cancelled());
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", stop);
      resolve();
    }, ms);
    signal?.addEventListener("abort", stop, { once: true });
  });
}

/**
 * Queues the job unit's identify, then polls its reply until it settles or the attempts run out. A repeat while the
 * first is still queued gets the same command back, so asking again after running out keeps waiting on one command.
 */
export async function identifyTracker(
  port: IdentifyPort,
  jobId: string,
  {
    signal,
    onReply,
    delays = IDENTIFY_POLL_DELAYS_MS,
    wait = abortableWait,
  }: {
    signal?: AbortSignal;
    onReply?: (reply: IdentifyReplyOut) => void;
    delays?: readonly number[];
    wait?: (ms: number, signal?: AbortSignal) => Promise<void>;
  } = {},
): Promise<IdentifyOutcome> {
  if (signal?.aborted) {
    throw cancelled();
  }
  const { command_id: commandId } = await port.identify(jobId);
  let reply: IdentifyReplyOut | null = null;
  for (const delay of delays) {
    await wait(delay, signal);
    reply = await port.identifyReply(jobId, commandId, signal);
    onReply?.(reply);
    if (identifySettled(reply)) {
      return { commandId, reply, settled: true };
    }
  }

  return { commandId, reply, settled: false };
}
