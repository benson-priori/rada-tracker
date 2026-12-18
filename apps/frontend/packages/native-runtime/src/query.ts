import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppState } from "react-native";

import { LiveRefresh } from "./refresh";
import { restartHolds } from "./restart-holds";

/**
 * How long a screen's figures stay fresh after they arrive. Coming back to the app sooner re-reads nothing: every
 * read is charged to the owner's daily API budget, and an owner who glances at the app all day otherwise spends it
 * on figures that have not changed, then is refused everywhere until the next operating day.
 */
export const FRESH_FOR_MS = 30_000;

/**
 * Calls `onReturn` with how long the app was away, each time it comes back from the background. iOS also reports
 * `inactive` for a pulled-down notification shade, the app switcher and the Face ID prompt; none of those is a return,
 * and treating them as one re-read every screen each time the fingerprint or face was asked for.
 */
export function useReturnFromBackground(onReturn: (awayMs: number) => void): void {
  const latest = useRef(onReturn);
  useEffect(() => {
    latest.current = onReturn;
  }, [onReturn]);
  useEffect(() => {
    let leftAt: number | null = null;
    const listener = AppState.addEventListener("change", (state) => {
      if (state === "background") {
        leftAt ??= Date.now();
      } else if (state === "active" && leftAt !== null) {
        const away = Math.max(0, Date.now() - leftAt);
        leftAt = null;
        latest.current(away);
      }
    });

    return () => listener.remove();
  }, []);
}

/** Whether figures read at `readAt` (null when the last read failed or none has finished) should be read again. */
export function isStale(readAt: number | null, now: number, freshForMs = FRESH_FOR_MS): boolean {
  return readAt === null || now - readAt >= freshForMs;
}

/** iOS's `inactive` (the app switcher, the notification shade, the Face ID prompt) is not in front either. */
const inFront = (state: string | null | undefined) =>
  state !== "background" && state !== "inactive";

/** Whether the app is in front; follows `AppState` only while `enabled`, so a screen that never polls adds no listener. */
function useInFront(enabled: boolean): boolean {
  const [front, setFront] = useState(() => inFront(AppState.currentState));
  useEffect(() => {
    if (!enabled) {
      return;
    }
    const listener = AppState.addEventListener("change", (state) => setFront(inFront(state)));

    return () => listener.remove();
  }, [enabled]);

  return front;
}

export interface NativeQueryOptions<T = unknown> {
  /** A screen out of sight: a return from the background marks it stale, and it reads again once it is in sight. */
  paused?: boolean;
  /**
   * For figures that move while the person watches, such as the live map: read again this often while the screen is
   * in sight and the app is in front (`LiveRefresh`). These re-reads are quiet: the figures stay and `loading` stays
   * false, so a pull-to-refresh spinner does not flash on every one, and a failed one keeps the figures beside its
   * error. Left out, the figures are read when the screen opens and as above.
   */
  refreshEveryMs?: number | undefined;
  /** Figures already read elsewhere, shown at once while this screen's own first read runs. */
  seed?: T | null | undefined;
}

/**
 * One read for a screen. A re-read (pull to refresh, or the app coming back after `FRESH_FOR_MS`) keeps the figures
 * on screen until the new ones arrive, and keeps them, beside the error, when the re-read fails: a dropped connection
 * no longer blanks a screen the owner was reading. A different read (`load` changed) starts empty, so one vehicle's
 * figures never show under another's name.
 */
export function useNativeQuery<T>(
  load: (signal: AbortSignal) => Promise<T>,
  { paused = false, refreshEveryMs, seed }: NativeQueryOptions<T> = {},
) {
  const [version, setVersion] = useState(0);
  const readAt = useRef<number | null>(null);
  const due = useRef(false);
  const hidden = useRef(paused);
  const quiet = useRef(false);
  const refresh = useMemo(
    () =>
      refreshEveryMs
        ? new LiveRefresh(refreshEveryMs, () => {
            quiet.current = true;
            setVersion((value) => value + 1);
          })
        : null,
    [refreshEveryMs],
  );
  const front = useInFront(refresh !== null);
  useEffect(() => {
    refresh?.watch(!paused && front);
  }, [refresh, paused, front]);
  useEffect(() => () => refresh?.stop(), [refresh]);
  useReturnFromBackground(
    useCallback(() => {
      if (!isStale(readAt.current, Date.now())) {
        return;
      }
      if (hidden.current) {
        due.current = true;
      } else {
        setVersion((value) => value + 1);
      }
    }, []),
  );
  useEffect(() => {
    hidden.current = paused;
    if (!paused && due.current) {
      due.current = false;
      setVersion((value) => value + 1);
    }
  }, [paused]);
  const [state, setState] = useState<{
    data: T | null;
    loading: boolean;
    error: unknown;
  }>(() => ({
    data: seed ?? null,
    loading: true,
    error: null,
  }));
  const shown = useRef(load);
  useEffect(() => {
    const controller = new AbortController();
    const fresh = shown.current !== load;
    shown.current = load;
    const silent = quiet.current && !fresh;
    quiet.current = false;
    if (fresh) {
      readAt.current = null;
    }
    if (!silent) {
      setState((previous) => ({
        data: fresh ? null : previous.data,
        loading: true,
        error: null,
      }));
    }
    refresh?.started();
    void load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) {
          readAt.current = Date.now();
          setState({
            data,
            loading: false,
            error: null,
          });
          refresh?.succeeded();
        }
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          readAt.current = null;
          setState((previous) => ({
            data: fresh ? null : previous.data,
            loading: false,
            error,
          }));
          refresh?.failed(error);
        }
      },
    );

    return () => controller.abort();
  }, [load, version, refresh]);

  return {
    ...state,
    reload: useCallback(() => setVersion((value) => value + 1), []),
  };
}

export function useNativeMutation<T, R>(perform: (input: T) => Promise<R>) {
  const running = useRef(false);
  const mounted = useRef(true);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    mounted.current = true;

    return () => {
      mounted.current = false;
    };
  }, []);
  const run = useCallback(
    async (
      input: T,
    ): Promise<
      | {
          ok: true;
          value: R;
        }
      | {
          ok: false;
        }
    > => {
      if (running.current) {
        return {
          ok: false,
        };
      }
      running.current = true;
      const release = restartHolds.take();
      setPending(true);
      setError(null);
      try {
        const value = await perform(input);

        return mounted.current
          ? {
              ok: true,
              value,
            }
          : {
              ok: false,
            };
      } catch (caught) {
        if (mounted.current) {
          setError(caught);
        }

        return {
          ok: false,
        };
      } finally {
        running.current = false;
        release();
        if (mounted.current) {
          setPending(false);
        }
      }
    },
    [perform],
  );

  return {
    run,
    pending,
    error,
    reset: useCallback(() => setError(null), []),
  };
}
