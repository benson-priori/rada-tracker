import { APP_LOCK_GRACE_MS, AppLockedContext, type NativeSession } from "@rada/native-runtime";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { AppState, BackHandler, Keyboard, StyleSheet, View } from "react-native";

import { PinEntry } from "./pin-entry";
import { PinReset } from "./pin-reset";
import type { SignedIn } from "./sign-in";
import { AuthFrame } from "./ui";

/** Locked when the app opens on a stored session and after five minutes away; never while signed out, in demo, or
 *  before the owner has a PIN. While locked the app's screens are unmounted, so nothing fetches or shows fleet data
 *  with the stored session before the PIN replaces it. */
export function useOwnerLock(
  session: Pick<NativeSession, "actor" | "loading" | "demo">,
  pinSet: boolean | null,
) {
  const [locked, setLocked] = useState(true);
  const hiddenAt = useRef<number | null>(null);
  const signedOut = !session.loading && !session.actor;
  useEffect(() => {
    if (signedOut) {
      setLocked(false);
    }
  }, [signedOut]);
  useEffect(() => {
    const listener = AppState.addEventListener("change", (state) => {
      if (state === "background") {
        hiddenAt.current = performance.now();
      } else if (state === "active" && hiddenAt.current !== null) {
        if (performance.now() - hiddenAt.current >= APP_LOCK_GRACE_MS) {
          setLocked(true);
        }
        hiddenAt.current = null;
      }
    });

    return () => listener.remove();
  }, []);
  const unlock = useCallback(() => setLocked(false), []);

  return {
    locked: locked && Boolean(session.actor) && !session.demo && pinSet !== false,
    unlock,
  };
}

export function OwnerLock({
  session,
  locked,
  onUnlocked,
  onChangeNumber,
  children,
}: {
  session: NativeSession;
  locked: boolean;
  onUnlocked: (result: SignedIn) => void;
  onChangeNumber: () => void;
  children: ReactNode;
}) {
  const [resetting, setResetting] = useState<"forgot" | "first" | null>(null);
  const [phone, setPhone] = useState<string | null>(null);
  useEffect(() => {
    if (!locked) {
      setResetting(null);

      return;
    }
    Keyboard.dismiss();
    void session.device().then((device) => setPhone(device?.phone ?? null));
    const subscription = BackHandler.addEventListener("hardwareBackPress", () => true);

    return () => subscription.remove();
  }, [locked, session]);

  return (
    <AppLockedContext.Provider value={locked}>
      <View style={styles.fill}>
        {locked ? (
          <AuthFrame>
            {resetting ? (
              <PinReset
                session={session}
                fixedPhone={phone}
                initialPhone={phone ?? ""}
                onUpdated={(pin, notice) => onUnlocked({ pin, viaGlance: false, notice })}
                onFinish={() => undefined}
                onCancel={() => setResetting(null)}
                firstPin={resetting === "first"}
              />
            ) : (
              <PinEntry
                session={session}
                phone={phone}
                onSignedIn={(pin, viaGlance) => onUnlocked({ pin, viaGlance, notice: null })}
                onForgot={() => setResetting("forgot")}
                onNoPin={() => setResetting("first")}
                onChangeNumber={onChangeNumber}
              />
            )}
          </AuthFrame>
        ) : (
          children
        )}
      </View>
    </AppLockedContext.Provider>
  );
}

const styles = StyleSheet.create({
  fill: {
    flex: 1,
  },
});
