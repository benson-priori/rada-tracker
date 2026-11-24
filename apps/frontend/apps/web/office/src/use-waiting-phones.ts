"use client";

import { useEffect, useSyncExternalStore } from "react";

import type { WaitingPhones } from "./waiting-phones";

export const WAITING_POLL_MS = 60_000;

/** Keeps the count fresh while the page is visible: at once, then every minute and whenever the tab is shown again.
 *  A failed read keeps the last count: the count only points at the panel, which shows its own errors. */
export function useWaitingPhones(waiting: WaitingPhones, enabled: boolean): number {
  useEffect(() => {
    if (!enabled) {
      return;
    }
    const controller = new AbortController();
    const refresh = () => {
      if (document.visibilityState === "visible") {
        waiting.refresh(controller.signal).catch(() => undefined);
      }
    };
    refresh();
    const timer = window.setInterval(refresh, WAITING_POLL_MS);
    document.addEventListener("visibilitychange", refresh);

    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [waiting, enabled]);
  const total = useSyncExternalStore(waiting.subscribe, waiting.total, () => 0);

  return enabled ? total : 0;
}
