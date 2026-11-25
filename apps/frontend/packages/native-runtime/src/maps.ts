import Constants from "expo-constants";
import { Platform } from "react-native";
import { z } from "zod";

const ExtraSchema = z.object({ googleMaps: z.object({ ios: z.boolean(), android: z.boolean() }) });

/** Whether this build carries a Google Maps SDK key for the platform it runs on; app.config.ts records it in `extra`. */
export function googleMapsKeyed(): boolean {
  const keyed = ExtraSchema.safeParse(Constants.expoConfig?.extra).data?.googleMaps;

  return Platform.OS === "ios"
    ? keyed?.ios === true
    : Platform.OS === "android" && keyed?.android === true;
}
