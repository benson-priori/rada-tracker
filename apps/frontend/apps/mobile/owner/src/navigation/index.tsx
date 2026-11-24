import { isOperationAvailable, type Me } from "@rada/contracts";
import { brand, brandFonts } from "@rada/design-tokens";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { StyleSheet, View } from "react-native";

import { AccountScreen } from "../account";
import { ChangePinScreen } from "../account/change-pin";
import { AlertsScreen } from "../alerts";
import { useOwnerSession } from "../context";
import { FleetScreen } from "../fleet";
import { HomeScreen } from "../home";
import { FullMapScreen } from "../map";
import { MoneyScreen, ReportsScreen } from "../screens";
import { TripScreen } from "../trip";
import { VehicleScreen } from "../vehicle";
import type { RootParams, TabParams } from "./routes";

const Tab = createBottomTabNavigator<TabParams>();
const Stack = createNativeStackNavigator<RootParams>();

export function ownerAccess(actor: Me | null, demo: boolean) {
  const permissions = actor?.permissions ?? [];
  const fleet = permissions.includes("fleet_view");

  return {
    fleet,
    alerts: fleet && (demo || isOperationAvailable("alerts")),
    money: permissions.includes("payments_view") && (demo || isOperationAvailable("hesabu")),
  };
}

export function useOwnerAccess() {
  const { actor, demo } = useOwnerSession();

  return ownerAccess(actor, demo);
}

function OwnerTabs() {
  const access = useOwnerAccess();

  return (
    <Tab.Navigator
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: brand.navy,
        tabBarInactiveTintColor: brand.muted,
        tabBarLabelStyle: styles.tabLabel,
        tabBarStyle: styles.tabBar,
        tabBarIcon: ({ focused }) => <View style={focused ? styles.activeDot : styles.dot} />,
      }}
    >
      {access.fleet ? (
        <>
          <Tab.Screen name="Home" component={HomeScreen} />
          <Tab.Screen name="Fleet" component={FleetScreen} />
        </>
      ) : null}
      {access.alerts ? <Tab.Screen name="Alerts" component={AlertsScreen} /> : null}
      <Tab.Screen name="Account" component={AccountScreen} />
    </Tab.Navigator>
  );
}

export function OwnerNavigator() {
  const access = useOwnerAccess();

  return (
    <Stack.Navigator
      screenOptions={{
        headerTintColor: brand.navy,
        headerStyle: styles.header,
        headerTitleStyle: styles.headerTitle,
        headerShadowVisible: false,
        headerBackButtonDisplayMode: "minimal",
      }}
    >
      <Stack.Screen name="Tabs" component={OwnerTabs} options={{ headerShown: false }} />
      {access.fleet ? (
        <>
          <Stack.Screen name="Vehicle" component={VehicleScreen} options={{ title: "" }} />
          <Stack.Screen name="Trip" component={TripScreen} options={{ title: "Trip" }} />
          <Stack.Screen name="FullMap" component={FullMapScreen} options={{ headerShown: false }} />
          <Stack.Screen name="Reports" component={ReportsScreen} options={{ title: "Reports" }} />
        </>
      ) : null}
      {access.money ? (
        <Stack.Screen name="Money" component={MoneyScreen} options={{ title: "M-Pesa" }} />
      ) : null}
      <Stack.Screen
        name="ChangePin"
        component={ChangePinScreen}
        options={{ title: "Change PIN" }}
      />
    </Stack.Navigator>
  );
}

const styles = StyleSheet.create({
  header: {
    backgroundColor: brand.cream,
  },
  headerTitle: {
    fontFamily: brandFonts.heading,
    color: brand.navy,
  },
  tabBar: {
    backgroundColor: brand.paper,
    borderTopColor: brand.line,
  },
  tabLabel: {
    fontFamily: brandFonts.heading,
    fontSize: 12,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 4,
    backgroundColor: brand.line,
  },
  activeDot: {
    width: 9,
    height: 9,
    borderRadius: 5,
    backgroundColor: brand.orange,
  },
});
