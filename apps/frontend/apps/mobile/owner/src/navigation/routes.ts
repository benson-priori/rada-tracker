import type { PushTap } from "@rada/native-runtime";
import type { BottomTabScreenProps } from "@react-navigation/bottom-tabs";
import type { NavigatorScreenParams } from "@react-navigation/native";
import type { CompositeScreenProps } from "@react-navigation/native";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";

export const FLEET_STATUSES = ["live", "stopped", "offline", "unknown"] as const;

export type FleetStatus = (typeof FLEET_STATUSES)[number];

export type TabParams = {
  Home: undefined;
  Fleet: { status?: FleetStatus } | undefined;
  Alerts: PushTap | undefined;
  Reports: undefined;
  Account: undefined;
};

export type RootParams = {
  Tabs: NavigatorScreenParams<TabParams> | undefined;
  Vehicle: { vehicleId: string };
  Trip: { tripId: string; vehicleId: string };
  FullMap: undefined;
  Follow: { vehicleId: string };
  NameArea: undefined;
  Money: undefined;
  ChangePin: undefined;
};

export type RootScreenProps<Name extends keyof RootParams> = NativeStackScreenProps<
  RootParams,
  Name
>;

export type TabScreenProps<Name extends keyof TabParams> = CompositeScreenProps<
  BottomTabScreenProps<TabParams, Name>,
  NativeStackScreenProps<RootParams>
>;

declare global {
  // eslint-disable-next-line @typescript-eslint/no-namespace
  namespace ReactNavigation {
    // eslint-disable-next-line @typescript-eslint/no-empty-object-type
    interface RootParamList extends RootParams {}
  }
}
