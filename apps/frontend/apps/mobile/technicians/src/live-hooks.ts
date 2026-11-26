import { ApiError } from "@rada/api-client";
import type { DeviceStatusOut, FixOut, IdentifyReplyOut } from "@rada/contracts";
import {
  abortableWait,
  type IdentifyPort,
  identifyTracker,
  mergeFixes,
  nextLivePollMs,
  readTrackerLive,
  type TrackerLivePort,
} from "@rada/install";
import { useIsFocused } from "@react-navigation/native";
import { useCallback, useEffect, useRef, useState } from "react";
import { AppState } from "react-native";

/** True while this screen is the one shown and the app is in the foreground. */
export function useScreenActive(): boolean {
  const focused = useIsFocused();
  const [foreground, setForeground] = useState(AppState.currentState === "active");
  useEffect(() => {
    const listener = AppState.addEventListener("change", (state) =>
      setForeground(state === "active"),
    );

    return () => listener.remove();
  }, []);

  return focused && foreground;
}

const isAbort = (error: unknown) => error instanceof Error && error.name === "AbortError";

/** A refusal the next poll would only repeat: the job left its checks, or the unit is no longer this job's. */
const isFinal = (error: unknown) =>
  error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 429;

export type TrackerLive = {
  status: DeviceStatusOut | null;
  fixes: FixOut[];
  loading: boolean;
  error: unknown;
  paused: boolean;
};

/** Reads the unit's status and new fixes now, then every interval while `active`, backing off after failures. */
export function useTrackerLive(port: TrackerLivePort, jobId: string, active: boolean) {
  const [live, setLive] = useState<TrackerLive>({
    status: null,
    fixes: [],
    loading: false,
    error: null,
    paused: false,
  });
  const fixes = useRef<FixOut[]>([]);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!active) {
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    void (async () => {
      let failures = 0;
      while (!signal.aborted) {
        let retryAfter: number | null = null;
        setLive((value) => ({ ...value, loading: true, paused: false }));
        try {
          const read = await readTrackerLive(port, jobId, fixes.current.at(-1)?.time, signal);
          fixes.current = mergeFixes(fixes.current, read.fixes);
          failures = 0;
          setLive({
            status: read.status,
            fixes: fixes.current,
            loading: false,
            error: null,
            paused: false,
          });
        } catch (error) {
          if (signal.aborted || isAbort(error)) {
            return;
          }
          const final = isFinal(error);
          setLive((value) => ({ ...value, loading: false, error, paused: final }));
          if (final) {
            return;
          }
          failures += 1;
          retryAfter = error instanceof ApiError ? error.retryAfter : null;
        }
        try {
          await abortableWait(nextLivePollMs(failures, retryAfter), signal);
        } catch {
          return;
        }
      }
    })();

    return () => {
      controller.abort();
      setLive((value) => ({ ...value, loading: false }));
    };
  }, [port, jobId, active, revision]);

  return {
    ...live,
    refresh: useCallback(() => setRevision((value) => value + 1), []),
  };
}

export type IdentifyState =
  | { phase: "idle" }
  | { phase: "waiting"; reply: IdentifyReplyOut | null }
  | { phase: "done"; reply: IdentifyReplyOut | null; settled: boolean }
  | { phase: "stopped"; reply: IdentifyReplyOut | null }
  | { phase: "failed"; error: unknown };

/** Asks the unit to identify itself and follows the reply; leaving the screen (`active` false) stops the polling. */
export function useIdentify(port: IdentifyPort, jobId: string, active: boolean) {
  const [state, setState] = useState<IdentifyState>({ phase: "idle" });
  const running = useRef<AbortController | null>(null);
  useEffect(() => {
    if (!active) {
      running.current?.abort();
    }
  }, [active]);
  useEffect(() => () => running.current?.abort(), []);
  const run = useCallback(async () => {
    if (running.current && !running.current.signal.aborted) {
      return;
    }
    const controller = new AbortController();
    running.current = controller;
    let reply: IdentifyReplyOut | null = null;
    setState({ phase: "waiting", reply });
    try {
      const outcome = await identifyTracker(port, jobId, {
        signal: controller.signal,
        onReply: (value) => {
          reply = value;
          if (!controller.signal.aborted) {
            setState({ phase: "waiting", reply });
          }
        },
      });
      setState({ phase: "done", reply: outcome.reply, settled: outcome.settled });
    } catch (error) {
      setState(
        controller.signal.aborted || isAbort(error)
          ? { phase: "stopped", reply }
          : { phase: "failed", error },
      );
    } finally {
      if (running.current === controller) {
        running.current = null;
      }
    }
  }, [port, jobId]);

  return { state, run };
}
