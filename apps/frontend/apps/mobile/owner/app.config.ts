import type { ConfigContext, ExpoConfig } from "expo/config";
import { z } from "zod";

const BuildEnvSchema = z.object({
  GOOGLE_MAPS_IOS_API_KEY: z.string().optional(),
  GOOGLE_MAPS_ANDROID_API_KEY: z.string().optional(),
  EAS_BUILD_PROFILE: z.string().optional(),
  EAS_BUILD_PLATFORM: z.string().optional(),
});

/**
 * app.json plus the Google Maps SDK keys. The keys are EAS environment variables, restricted in Google Cloud to
 * ke.rada.owner, and never committed. A store or preview build without them stops here instead of shipping a map
 * that cannot load.
 */
export default ({ config }: ConfigContext): ExpoConfig => {
  const env = BuildEnvSchema.parse(process.env);
  const iosGoogleMapsApiKey = env.GOOGLE_MAPS_IOS_API_KEY;
  const androidGoogleMapsApiKey = env.GOOGLE_MAPS_ANDROID_API_KEY;
  const profile = env.EAS_BUILD_PROFILE;
  const platform = env.EAS_BUILD_PLATFORM;
  const missing =
    platform === "ios"
      ? !iosGoogleMapsApiKey
      : platform === "android"
        ? !androidGoogleMapsApiKey
        : false;
  if ((profile === "preview" || profile === "production") && missing) {
    throw new Error(
      `The Google Maps key for ${platform} must be set as an EAS environment variable`,
    );
  }

  return {
    ...config,
    name: config.name ?? "Rada",
    slug: config.slug ?? "rada-owner",
    plugins: [
      ...(config.plugins ?? []),
      [
        "react-native-maps",
        {
          ...(iosGoogleMapsApiKey ? { iosGoogleMapsApiKey } : {}),
          ...(androidGoogleMapsApiKey ? { androidGoogleMapsApiKey } : {}),
        },
      ],
    ],
  };
};
