"use client";

import { ApiError } from "@rada/api-client";
import { useCallback, useEffect, useRef, useState } from "react";

import { pollDelay, pollRetryable } from "./polling";

export function useResource<T>(load: (signal: AbortSignal) => Promise<T>) {
  const [version, setVersion] = useState(0);
  const [state, setState] = useState<{
    data: T | null;
    error: unknown;
    loading: boolean;
  }>({
    data: null,
    error: null,
    loading: true,
  });
  useEffect(() => {
    const controller = new AbortController();
    setState({
      data: null,
      error: null,
      loading: true,
    });
    void load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) {
          setState({
            data,
            error: null,
            loading: false,
          });
        }
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            data: null,
            error,
            loading: false,
          });
        }
      },
    );

    return () => controller.abort();
  }, [load, version]);
  const reload = useCallback(() => setVersion((value) => value + 1), []);

  return {
    ...state,
    reload,
  };
}

/**
 * Loads now, then every `intervalMs` while the page is visible. Keeps the last good data through a failure,
 * backs off on errors worth repeating, stops on the rest until `reload`, and aborts on unmount.
 */
export function usePolling<T>(load: (signal: AbortSignal) => Promise<T>, intervalMs: number) {
  const [version, setVersion] = useState(0);
  const [state, setState] = useState<{
    data: T | null;
    error: unknown;
    loading: boolean;
  }>({
    data: null,
    error: null,
    loading: true,
  });
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    const schedule = () => {
      timer = setTimeout(() => void poll(), pollDelay(intervalMs, failures, Math.random()));
    };
    const poll = async () => {
      if (document.visibilityState === "hidden") {
        schedule();

        return;
      }
      try {
        const data = await load(controller.signal);
        if (controller.signal.aborted) {
          return;
        }
        failures = 0;
        setState({
          data,
          error: null,
          loading: false,
        });
        schedule();
      } catch (error: unknown) {
        if (controller.signal.aborted) {
          return;
        }
        failures += 1;
        setState((previous) => ({
          data: previous.data,
          error,
          loading: false,
        }));
        if (pollRetryable(error instanceof ApiError ? error.status : undefined)) {
          schedule();
        }
      }
    };
    setState((previous) => ({
      ...previous,
      loading: true,
    }));
    void poll();

    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [load, intervalMs, version]);
  const reload = useCallback(() => setVersion((value) => value + 1), []);

  return {
    ...state,
    reload,
  };
}

export function useMutation<TInput, TResult>(perform: (input: TInput) => Promise<TResult>) {
  const pendingRef = useRef(false);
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
      input: TInput,
    ): Promise<
      | {
          ok: true;
          value: TResult;
        }
      | {
          ok: false;
        }
    > => {
      if (pendingRef.current) {
        return {
          ok: false,
        };
      }
      pendingRef.current = true;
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
        pendingRef.current = false;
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

export function readableError(error: unknown): {
  message: string;
  reference: string | null;
} {
  return error instanceof ApiError
    ? {
        message: error.message,
        reference: error.requestId,
      }
    : {
        message: "The request could not be completed. Please try again.",
        reference: null,
      };
}
