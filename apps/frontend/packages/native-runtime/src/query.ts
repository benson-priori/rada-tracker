import { useCallback, useEffect, useRef, useState } from "react";
import { AppState } from "react-native";

export function useNativeQuery<T>(load: (signal: AbortSignal) => Promise<T>) {
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const listener = AppState.addEventListener("change", (state) => {
      if (state === "active") {
        setVersion((value) => value + 1);
      }
    });

    return () => listener.remove();
  }, []);
  const [state, setState] = useState<{
    data: T | null;
    loading: boolean;
    error: unknown;
  }>({
    data: null,
    loading: true,
    error: null,
  });
  useEffect(() => {
    const controller = new AbortController();
    setState({
      data: null,
      loading: true,
      error: null,
    });
    void load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) {
          setState({
            data,
            loading: false,
            error: null,
          });
        }
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            data: null,
            loading: false,
            error,
          });
        }
      },
    );

    return () => controller.abort();
  }, [load, version]);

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
