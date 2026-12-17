import { Lato_400Regular, Lato_700Bold, Lato_900Black, useFonts } from "@expo-google-fonts/lato";
import { brand, brandFonts } from "@rada/design-tokens";
import { nativeScopeKey, useNativeSession, usePushTap, useUpdateLook } from "@rada/native-runtime";
import { NativeButton, NativeError, NativeLoading, NativeTrustNotice } from "@rada/ui-native";
import { NavigationContainer, useNavigationContainerRef } from "@react-navigation/native";
import { hideAsync, preventAutoHideAsync } from "expo-splash-screen";
import { useCallback, useEffect, useState } from "react";
import { StyleSheet, Text } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";

import { AfterSignIn } from "./src/auth/after-sign-in";
import { OwnerLock, useOwnerLock } from "./src/auth/lock";
import { PinGate, usePinStatus } from "./src/auth/pin-gate";
import { OwnerSignIn, type SignedIn } from "./src/auth/sign-in";
import { OwnerContext } from "./src/context";
import { ownerAccess, OwnerNavigator } from "./src/navigation";
import { KeptNavigation } from "./src/navigation/kept-state";
import type { RootParams } from "./src/navigation/routes";

void preventAutoHideAsync().catch(() => undefined);

export default function App() {
  const [fontsLoaded, fontError] = useFonts({ Lato_400Regular, Lato_700Bold, Lato_900Black });
  const session = useNativeSession("owner");
  useUpdateLook();
  const { pinSet, markSet } = usePinStatus(session);
  const lock = useOwnerLock(session, pinSet);
  const { unlock } = lock;
  const navigation = useNavigationContainerRef<RootParams>();
  const [navigationReady, setNavigationReady] = useState(0);
  const [kept] = useState(() => new KeptNavigation());
  const [booted, setBooted] = useState(false);
  const [startAtEmail, setStartAtEmail] = useState(false);
  const [after, setAfter] = useState<SignedIn | null>(null);
  const { tap, done } = usePushTap(!session.demo);
  const ready = fontsLoaded || fontError !== null;
  const scope = session.actor ? nativeScopeKey(session.actor) : null;
  const restored = kept.restore(scope);
  useEffect(() => {
    if (!session.loading) {
      setBooted(true);
    }
  }, [session.loading]);
  useEffect(() => {
    if (ready && booted) {
      void hideAsync().catch(() => undefined);
    }
  }, [ready, booted]);
  useEffect(() => {
    if (!tap || !session.actor || session.loading || lock.locked || !navigationReady) {
      return;
    }
    if (!navigation.isReady()) {
      return;
    }
    if (ownerAccess(session.actor, session.demo).alerts) {
      navigation.navigate("Tabs", { screen: "Alerts", params: tap });
    }
    done();
  }, [
    tap,
    done,
    session.actor,
    session.demo,
    session.loading,
    lock.locked,
    navigationReady,
    navigation,
  ]);
  const signedIn = useCallback(
    (result: SignedIn) => {
      setStartAtEmail(false);
      setAfter(result);
      unlock();
    },
    [unlock],
  );
  const changeEmail = useCallback(() => {
    setStartAtEmail(true);
    void session.logout();
  }, [session]);
  const closeAfter = useCallback(() => setAfter(null), []);
  const pinChosen = useCallback(
    (pin: string) => {
      markSet();
      setAfter({ pin, viaGlance: false, notice: null });
    },
    [markSet],
  );

  if (!ready) {
    return null;
  }

  return (
    <SafeAreaProvider>
      <NativeTrustNotice trust={session.trust} />
      {session.locked ? (
        <SafeAreaView style={styles.locked}>
          <Text style={styles.title}>Your workspace is locked</Text>
          <Text style={styles.body}>Reconnect to finish signing out.</Text>
          <NativeError error={session.error} />
          <NativeButton label="Retry sign-out" onPress={() => void session.logout()} />
        </SafeAreaView>
      ) : !session.actor ? (
        booted ? (
          <OwnerSignIn session={session} startAtEmail={startAtEmail} onSignedIn={signedIn} />
        ) : (
          <NativeLoading />
        )
      ) : (
        <OwnerLock
          session={session}
          locked={lock.locked}
          onUnlocked={signedIn}
          onChangeEmail={changeEmail}
        >
          <OwnerContext.Provider key={nativeScopeKey(session.actor)} value={session}>
            <NavigationContainer
              ref={navigation}
              {...(restored ? { initialState: restored } : {})}
              onStateChange={(state) => kept.remember(scope, state)}
              onReady={() => setNavigationReady((count) => count + 1)}
            >
              <OwnerNavigator />
            </NavigationContainer>
            {/* Re-reading the account never covers the screens. They already hold what the person came for, each
                shows its own loading line, and session.loading turns true whenever a return from the background
                re-reads the account, so an overlay here put "Opening your workspace…" in front of a working app. */}
            {pinSet === false ? <PinGate session={session} onSet={pinChosen} /> : null}
            {after && !lock.locked && pinSet ? (
              <AfterSignIn result={after} onClose={closeAfter} />
            ) : null}
          </OwnerContext.Provider>
        </OwnerLock>
      )}
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  locked: {
    flex: 1,
    padding: 24,
    gap: 20,
    justifyContent: "center",
    backgroundColor: brand.cream,
  },
  title: {
    fontFamily: brandFonts.heading,
    fontSize: 26,
    color: brand.navy,
  },
  body: {
    fontFamily: brandFonts.text,
    fontSize: 16,
    color: brand.navy,
  },
});
