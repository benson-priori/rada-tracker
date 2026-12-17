import { requireOptionalNativeModule } from "expo";
import Constants from "expo-constants";
import { Platform } from "react-native";

import { builtWithMapsKey } from "./built-config";

/**
 * Whether this build carries a Google Maps SDK key for the platform it runs on; app.config.ts records it in `extra`.
 * Read from the config inside the installed app: `Constants.expoConfig` is the running update's once there is one, and
 * an update is published from a computer that cannot see the keys.
 */
export function googleMapsKeyed(): boolean {
  const installed = requireOptionalNativeModule<{ manifest?: unknown }>("ExponentConstants");

  return builtWithMapsKey(installed?.manifest ?? Constants.expoConfig, Platform.OS);
}
