import { brand } from "@rada/design-tokens";
import { nativeScopeKey, useAppLock, useNativeSession, useUpdateLook } from "@rada/native-runtime";
import {
  NativeAppLock,
  NativeAuthScreen,
  NativeButton,
  NativeError,
  NativeLoading,
  NativeTrustNotice,
} from "@rada/ui-native";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import {
  type InitialState,
  NavigationContainer,
  type NavigationState,
} from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { ClipboardList, UserRound } from "lucide-react-native";
import { useEffect, useState } from "react";
import { Alert, StyleSheet, Text } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";

import { AccountScreen } from "./src/account";
import { type JobRoutes, TechnicianContext, type TechnicianTabParams } from "./src/context";
import { JobScreen } from "./src/job";
import { JobsScreen } from "./src/jobs";
const Stack = createNativeStackNavigator<JobRoutes>();
const Tab = createBottomTabNavigator<TechnicianTabParams>();

function TechnicianTabs() {
  return (
    <Tab.Navigator
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: brand.navy,
        tabBarInactiveTintColor: brand.muted,
        tabBarStyle: {
          backgroundColor: brand.paper,
          borderTopColor: brand.line,
        },
        tabBarLabelStyle: {
          fontSize: 11,
          fontWeight: "700",
        },
      }}
    >
      <Tab.Screen
        name="Jobs"
        component={JobsScreen}
        options={{
          tabBarLabel: "Jobs",
          tabBarIcon: ({ color, focused }) => (
            <ClipboardList color={color} size={22} strokeWidth={focused ? 2.4 : 1.9} />
          ),
        }}
      />
      <Tab.Screen
        name="Account"
        component={AccountScreen}
        options={{
          tabBarLabel: "Account",
          tabBarIcon: ({ color, focused }) => (
            <UserRound color={color} size={22} strokeWidth={focused ? 2.4 : 1.9} />
          ),
        }}
      />
    </Tab.Navigator>
  );
}

export default function App() {
  const session = useNativeSession("technician");
  useUpdateLook();
  const lock = useAppLock(session, "Unlock Rada Fundi");
  const [booted, setBooted] = useState(false);
  const [kept] = useState(() => {
    let saved: { scope: string; state: NavigationState } | null = null;

    return {
      remember(scope: string | null, state: NavigationState | undefined) {
        saved = scope && state ? { scope, state } : null;
      },
      restore(scope: string | null): InitialState | undefined {
        return scope !== null && saved?.scope === scope ? saved.state : undefined;
      },
    };
  });
  const scope = session.actor ? nativeScopeKey(session.actor) : null;
  const restored = kept.restore(scope);
  useEffect(() => {
    if (!session.loading) {
      setBooted(true);
    }
  }, [session.loading]);
  const logout = () =>
    Alert.alert(
      "Sign out of Rada Fundi?",
      "You will need a new sign-in code to open your jobs again.",
      [
        {
          text: "Cancel",
          style: "cancel",
        },
        {
          text: "Sign out",
          style: "destructive",
          onPress: () => void session.logout(),
        },
      ],
    );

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
        booted ? (
          <>
            <NativeError error={session.error} />
            <NativeAuthScreen title="Fundi · for technicians" actions={session} />
            {session.loading ? <NativeLoading overlay /> : null}
          </>
        ) : (
          <NativeLoading />
        )
      ) : (
        <NativeAppLock lock={lock} title="Rada Fundi" onSignOut={logout}>
          <TechnicianContext.Provider key={nativeScopeKey(session.actor)} value={session}>
            <NavigationContainer
              {...(restored ? { initialState: restored } : {})}
              onStateChange={(state) => kept.remember(scope, state)}
            >
              <Stack.Navigator
                screenOptions={{
                  headerStyle: {
                    backgroundColor: brand.navy,
                  },
                  headerTintColor: brand.paper,
                }}
              >
                <Stack.Screen
                  name="Tabs"
                  component={TechnicianTabs}
                  options={{ headerShown: false }}
                />
                <Stack.Screen
                  name="Job"
                  component={JobScreen}
                  options={{ headerTitle: "Installation" }}
                />
              </Stack.Navigator>
            </NavigationContainer>
          </TechnicianContext.Provider>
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
    backgroundColor: brand.cream,
  },
  title: {
    fontSize: 24,
    fontWeight: "700",
    color: brand.navy,
  },
});
