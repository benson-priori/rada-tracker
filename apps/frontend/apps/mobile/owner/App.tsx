import { isOperationAvailable } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { nativeScopeKey, useAppLock, useNativeSession, usePushTap } from "@rada/native-runtime";
import {
  NativeAppLock,
  NativeAuthScreen,
  NativeButton,
  NativeError,
  NativeLoading,
  NativeTrustNotice,
} from "@rada/ui-native";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { NavigationContainer, useNavigationContainerRef } from "@react-navigation/native";
import { useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";

import { AccountScreen } from "./src/account";
import { OwnerContext } from "./src/context";
import { AlertsScreen, FleetScreen, MoneyScreen, ReportsScreen } from "./src/screens";
type Tabs = {
  Fleet: undefined;
  Alerts: { alertId: string; notice: string } | undefined;
  Reports: undefined;
  Hesabu: undefined;
  Account: undefined;
};
const Tab = createBottomTabNavigator<Tabs>();

export default function App() {
  const session = useNativeSession("owner");
  const lock = useAppLock(session, "Unlock Rada");
  const navigation = useNavigationContainerRef<Tabs>();
  const [navigationReady, setNavigationReady] = useState(0);
  const { tap, done } = usePushTap(!session.demo);
  const signedIn = Boolean(session.actor);
  useEffect(() => {
    if (!tap || !signedIn || session.loading || lock.locked || !navigationReady) {
      return;
    }
    if (!navigation.isReady()) {
      return;
    }
    if (navigation.getRootState()?.routeNames.includes("Alerts")) {
      navigation.navigate("Alerts", tap);
    }
    done();
  }, [tap, done, signedIn, session.loading, lock.locked, navigationReady, navigation]);

  return (
    <SafeAreaProvider>
      <NativeTrustNotice trust={session.trust} />
      {session.locked ? (
        <SafeAreaView style={styles.locked}>
          <Text style={styles.title}>Your workspace is locked</Text>
          <Text>Reconnect to finish signing out.</Text>
          <NativeError error={session.error} />
          <NativeButton label="Retry sign-out" onPress={() => void session.logout()} />
        </SafeAreaView>
      ) : !session.actor ? (
        session.loading ? (
          <NativeLoading />
        ) : (
          <>
            <NativeError error={session.error} />
            <NativeAuthScreen title="For your fleet" actions={session} />
          </>
        )
      ) : (
        <NativeAppLock lock={lock} title="Rada" onSignOut={() => void session.logout()}>
          <OwnerContext.Provider key={nativeScopeKey(session.actor)} value={session}>
            <NavigationContainer
              ref={navigation}
              onReady={() => setNavigationReady((count) => count + 1)}
            >
              <Tab.Navigator
                screenOptions={{
                  headerStyle: {
                    backgroundColor: colors.night,
                  },
                  headerTintColor: "white",
                  headerTitle: "rada",
                  headerTitleStyle: {
                    fontSize: 27,
                    fontWeight: "800",
                  },
                  tabBarActiveTintColor: colors.night,
                  tabBarInactiveTintColor: colors.muted,
                  tabBarStyle: {
                    borderTopColor: colors.line,
                  },
                  tabBarIcon: ({ focused }) => (
                    <View style={focused ? styles.activeDot : styles.dot} />
                  ),
                }}
              >
                {session.actor.permissions.includes("fleet_view") ? (
                  <>
                    <Tab.Screen name="Fleet" component={FleetScreen} />
                    {session.demo || isOperationAvailable("alerts") ? (
                      <Tab.Screen name="Alerts" component={AlertsScreen} />
                    ) : null}
                    <Tab.Screen name="Reports" component={ReportsScreen} />
                  </>
                ) : null}
                {session.actor.permissions.includes("payments_view") &&
                (session.demo || isOperationAvailable("hesabu")) ? (
                  <Tab.Screen name="Hesabu" component={MoneyScreen} />
                ) : null}
                <Tab.Screen name="Account" component={AccountScreen} />
              </Tab.Navigator>
            </NavigationContainer>
            {session.loading ? <NativeLoading overlay /> : null}
          </OwnerContext.Provider>
        </NativeAppLock>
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
    backgroundColor: colors.ground,
  },
  title: {
    fontSize: 26,
    fontWeight: "700",
    color: colors.night,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 4,
    backgroundColor: colors.line,
  },
  activeDot: {
    width: 9,
    height: 9,
    borderRadius: 5,
    backgroundColor: colors.accent,
  },
});
