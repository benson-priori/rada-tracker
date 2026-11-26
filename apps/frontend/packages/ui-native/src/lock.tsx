import { colors } from "@rada/design-tokens";
import { type AppLock, AppLockedContext, type UnlockProblem } from "@rada/native-runtime";
import { type ReactNode, useEffect } from "react";
import { BackHandler, Keyboard, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { NativeButton } from "./controls";

const PROBLEMS: Record<UnlockProblem, string> = {
  failed: "That did not unlock the app. Try again.",
  no_device_lock:
    "This phone has no screen lock. Set a PIN, pattern or fingerprint in the phone's settings, then try again, or sign out.",
};

export function NativeAppLock({
  lock,
  title,
  onSignOut,
  children,
}: {
  lock: AppLock;
  title: string;
  onSignOut: () => void;
  children: ReactNode;
}) {
  useEffect(() => {
    if (lock.locked) {
      Keyboard.dismiss();
    }
  }, [lock.locked]);

  return (
    <AppLockedContext.Provider value={lock.locked}>
      <View style={styles.fill}>
        <View
          style={styles.fill}
          pointerEvents={lock.locked ? "none" : "auto"}
          accessibilityElementsHidden={lock.locked}
          importantForAccessibility={lock.locked ? "no-hide-descendants" : "auto"}
        >
          {children}
        </View>
        {lock.locked ? (
          <LockScreen
            title={title}
            unlocking={lock.unlocking}
            problem={lock.problem}
            onUnlock={lock.unlock}
            onSignOut={onSignOut}
          />
        ) : null}
      </View>
    </AppLockedContext.Provider>
  );
}

function LockScreen({
  title,
  unlocking,
  problem,
  onUnlock,
  onSignOut,
}: {
  title: string;
  unlocking: boolean;
  problem: UnlockProblem | null;
  onUnlock: () => Promise<void>;
  onSignOut: () => void;
}) {
  useEffect(() => {
    void onUnlock();
  }, [onUnlock]);
  useEffect(() => {
    const subscription = BackHandler.addEventListener("hardwareBackPress", () => true);

    return () => subscription.remove();
  }, []);

  return (
    <SafeAreaView style={styles.cover}>
      <View style={styles.content}>
        <View style={styles.brand}>
          <Text style={styles.wordmark}>rada</Text>
          <Text style={styles.brandSub}>{title}</Text>
        </View>
        <Text style={styles.title}>Locked</Text>
        <Text style={styles.description}>
          Unlock with your fingerprint, face or phone PIN to carry on where you left off.
        </Text>
        {problem ? (
          <Text accessibilityRole="alert" style={styles.problem}>
            {PROBLEMS[problem]}
          </Text>
        ) : null}
        <NativeButton
          label={unlocking ? "Waiting for the phone…" : "Unlock"}
          disabled={unlocking}
          onPress={() => void onUnlock()}
        />
        <NativeButton label="Sign out" disabled={unlocking} onPress={onSignOut} />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  fill: {
    flex: 1,
  },
  cover: {
    ...StyleSheet.absoluteFill,
    backgroundColor: colors.card,
  },
  content: {
    flexGrow: 1,
    justifyContent: "center",
    padding: 26,
    gap: 20,
  },
  brand: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    marginBottom: 38,
  },
  wordmark: {
    fontSize: 36,
    fontWeight: "800",
    letterSpacing: -2,
    color: colors.night,
  },
  brandSub: {
    color: colors.muted,
    fontSize: 13,
  },
  title: {
    fontSize: 32,
    fontWeight: "700",
    color: colors.night,
    letterSpacing: -1,
  },
  description: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 23,
  },
  problem: {
    color: colors.warning,
    backgroundColor: colors.warningSoft,
    padding: 14,
    borderRadius: 10,
    lineHeight: 21,
  },
});
