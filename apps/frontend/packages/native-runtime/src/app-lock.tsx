import { authenticateAsync, getEnrolledLevelAsync, SecurityLevel } from "expo-local-authentication";
import { usePreventScreenCapture } from "expo-screen-capture";
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { AppState } from "react-native";

export const APP_LOCK_GRACE_MS = 5 * 60_000;

export const AppLockedContext = createContext(false);

export function useAppLocked(): boolean {
  return useContext(AppLockedContext);
}

export type UnlockProblem = "failed" | "no_device_lock";

export interface AppLock {
  locked: boolean;
  unlocking: boolean;
  problem: UnlockProblem | null;
  unlock: () => Promise<void>;
}

const CANCELLED = new Set(["user_cancel", "system_cancel", "app_cancel"]);

export function useAppLock(
  session: { actor: unknown; loading: boolean; demo: boolean },
  prompt: string,
  { graceMs = APP_LOCK_GRACE_MS, now = Date.now }: { graceMs?: number; now?: () => number } = {},
): AppLock {
  const [locked, setLocked] = useState(true);
  const [unlocking, setUnlocking] = useState(false);
  const [problem, setProblem] = useState<UnlockProblem | null>(null);
  const hiddenAt = useRef<number | null>(null);
  const unlockingRef = useRef(false);
  const signedOut = !session.loading && !session.actor;
  useEffect(() => {
    if (signedOut) {
      setLocked(false);
      setProblem(null);
    }
  }, [signedOut]);
  useEffect(() => {
    const listener = AppState.addEventListener("change", (state) => {
      if (state === "background") {
        hiddenAt.current = now();
      } else if (state === "active" && hiddenAt.current !== null) {
        if (now() - hiddenAt.current >= graceMs) {
          setLocked(true);
          setProblem(null);
        }
        hiddenAt.current = null;
      }
    });

    return () => listener.remove();
  }, [graceMs, now]);
  const unlock = useCallback(async () => {
    if (unlockingRef.current) {
      return;
    }
    unlockingRef.current = true;
    setUnlocking(true);
    try {
      if ((await getEnrolledLevelAsync()) === SecurityLevel.NONE) {
        setProblem("no_device_lock");

        return;
      }
      const result = await authenticateAsync({ promptMessage: prompt, cancelLabel: "Cancel" });
      if (result.success) {
        setLocked(false);
        setProblem(null);
      } else {
        setProblem(CANCELLED.has(result.error) ? null : "failed");
      }
    } catch {
      setProblem("failed");
    } finally {
      unlockingRef.current = false;
      setUnlocking(false);
    }
  }, [prompt]);

  return {
    locked: locked && Boolean(session.actor) && !session.demo,
    unlocking,
    problem,
    unlock,
  };
}

export function NoScreenCapture(): null {
  usePreventScreenCapture(useId());

  return null;
}
