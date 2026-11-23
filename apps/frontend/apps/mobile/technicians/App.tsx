import { colors } from "@rada/design-tokens";
import { nativeScopeKey, useAppLock, useNativeSession } from "@rada/native-runtime";
import {
  NativeAppLock,
  NativeAuthScreen,
  NativeButton,
  NativeError,
  NativeLoading,
  NativeTrustNotice,
} from "@rada/ui-native";
import { NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { Alert, StyleSheet, Text } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";

import { AccountScreen } from "./src/account";
import { type JobRoutes, TechnicianContext } from "./src/context";
import { JobScreen } from "./src/job";
import { JobsScreen } from "./src/jobs";
const Stack = createNativeStackNavigator<JobRoutes>();

export default function App() {
  const session = useNativeSession("technician");
  const lock = useAppLock(session, "Unlock Rada Fundi");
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
        session.loading ? (
          <NativeLoading />
        ) : (
          <>
            <NativeError error={session.error} />
            <NativeAuthScreen title="Fundi · for technicians" actions={session} />
          </>
        )
      ) : (
        <NativeAppLock lock={lock} title="Rada Fundi" onSignOut={logout}>
          <TechnicianContext.Provider key={nativeScopeKey(session.actor)} value={session}>
            <NavigationContainer>
              <Stack.Navigator
                screenOptions={{
                  headerStyle: {
                    backgroundColor: colors.night,
                  },
                  headerTintColor: "white",
                  headerTitle: "Rada Fundi",
                  headerRight: () => <NativeButton label="Sign out" onPress={logout} />,
                }}
              >
                <Stack.Screen name="Jobs" component={JobsScreen} />
                <Stack.Screen name="Job" component={JobScreen} />
                <Stack.Screen name="Account" component={AccountScreen} />
              </Stack.Navigator>
            </NavigationContainer>
            {session.loading ? <NativeLoading overlay /> : null}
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
    backgroundColor: colors.ground,
  },
  title: {
    fontSize: 26,
    fontWeight: "700",
    color: colors.night,
  },
});
