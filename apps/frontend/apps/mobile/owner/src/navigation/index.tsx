import { can } from "@rada/access";
import { isOperationAvailable, type Me } from "@rada/contracts";
import { brand, brandFonts } from "@rada/design-tokens";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import {
  createNativeStackNavigator,
  type NativeStackNavigationProp,
} from "@react-navigation/native-stack";
import { House } from "lucide-react-native";
import { Pressable, StyleSheet } from "react-native";

import { AccountScreen } from "../account";
import { ChangePinScreen } from "../account/change-pin";
import { AlertsScreen } from "../alerts";
import { useOwnerSession } from "../context";
import { FleetScreen } from "../fleet";
import { HomeScreen } from "../home";
import { FullMapScreen } from "../map";
import { placeNamingOffered } from "../map/data";
import { FollowScreen } from "../map/follow-screen";
import { NameAreaScreen } from "../map/name-area-screen";
import { canNamePlaces } from "../map/routes";
import { ReportsScreen } from "../reports";
import { MoneyScreen } from "../screens";
import { TripScreen } from "../trip";
import { VehicleScreen } from "../vehicle";
import { TabIcon } from "./icons";
import type { RootParams, TabParams } from "./routes";

const Tab = createBottomTabNavigator<TabParams>();
const Stack = createNativeStackNavigator<RootParams>();

export function ownerAccess(actor: Me | null, demo: boolean) {
  const fleet = can(actor, "fleet_view");

  return {
    fleet,
    alerts: fleet && (demo || isOperationAvailable("alerts")),
    naming: fleet && canNamePlaces(actor?.permissions ?? [], placeNamingOffered(), demo),
    money: can(actor, "payments_view") && (demo || isOperationAvailable("hesabu")),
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
      screenOptions={({ route }) => ({
        headerShown: false,
        tabBarActiveTintColor: brand.navy,
        tabBarInactiveTintColor: brand.muted,
        tabBarLabelStyle: styles.tabLabel,
        tabBarStyle: styles.tabBar,
        tabBarIcon: ({ color, focused }) => (
          <TabIcon name={route.name} color={color} focused={focused} />
        ),
      })}
    >
      {access.fleet ? (
        <>
          <Tab.Screen name="Home" component={HomeScreen} />
          <Tab.Screen name="Fleet" component={FleetScreen} />
        </>
      ) : null}
      {access.alerts ? <Tab.Screen name="Alerts" component={AlertsScreen} /> : null}
      {access.fleet ? <Tab.Screen name="Reports" component={ReportsScreen} /> : null}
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
          <Stack.Screen name="Vehicle" component={VehicleScreen} options={withHome("")} />
          <Stack.Screen name="Trip" component={TripScreen} options={withHome("Trip")} />
          <Stack.Screen name="FullMap" component={FullMapScreen} options={{ headerShown: false }} />
          <Stack.Screen name="Follow" component={FollowScreen} options={withHome("Live")} />
        </>
      ) : null}
      {access.naming ? (
        <Stack.Screen
          name="NameArea"
          component={NameAreaScreen}
          options={{ title: "Name this place" }}
        />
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

/** A bus page can sit several pages deep (bus, trip, live), so its header also carries one tap back to Home. */
function withHome(title: string) {
  return ({ navigation }: { navigation: NativeStackNavigationProp<RootParams> }) => ({
    title,
    headerRight: () => (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Home"
        hitSlop={10}
        onPress={() => navigation.popTo("Tabs", { screen: "Home" })}
      >
        <House color={brand.navy} size={22} strokeWidth={2.2} />
      </Pressable>
    ),
  });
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
});
