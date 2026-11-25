import type { ConfigContext, ExpoConfig } from "expo/config";
import { z } from "zod";

const BuildEnvSchema = z.object({
  GOOGLE_MAPS_IOS_API_KEY: z.string().optional(),
  GOOGLE_MAPS_ANDROID_API_KEY: z.string().optional(),
  GOOGLE_SERVICES_JSON: z.string().optional(),
  EAS_BUILD_PROFILE: z.string().optional(),
  EAS_BUILD_PLATFORM: z.string().optional(),
});

/**
 * app.json plus the Google Maps SDK keys and, on Android, Firebase's google-services.json for push. The keys are EAS
 * environment variables, restricted in Google Cloud to ke.rada.owner; GOOGLE_SERVICES_JSON is an EAS file variable,
 * so it holds the path EAS wrote the file to. None of them is ever committed. A store or preview build without what
 * its platform needs stops here instead of shipping a map that cannot load or push that cannot arrive.
 */
export default ({ config }: ConfigContext): ExpoConfig => {
  const env = BuildEnvSchema.parse(process.env);
  const iosGoogleMapsApiKey = env.GOOGLE_MAPS_IOS_API_KEY;
  const androidGoogleMapsApiKey = env.GOOGLE_MAPS_ANDROID_API_KEY;
  const googleServicesFile = env.GOOGLE_SERVICES_JSON;
  const profile = env.EAS_BUILD_PROFILE;
  const platform = env.EAS_BUILD_PLATFORM;
  const needed: Record<string, string | undefined> =
    platform === "ios"
      ? { GOOGLE_MAPS_IOS_API_KEY: iosGoogleMapsApiKey }
      : platform === "android"
        ? {
            GOOGLE_MAPS_ANDROID_API_KEY: androidGoogleMapsApiKey,
            GOOGLE_SERVICES_JSON: googleServicesFile,
          }
        : {};
  const missing = Object.keys(needed).filter((name) => !needed[name]);
  if ((profile === "preview" || profile === "production") && missing.length > 0) {
    throw new Error(
      `${missing.join(" and ")} must be set as EAS environment variables for a ${profile} ${platform} build`,
    );
  }

  return {
    ...config,
    name: config.name ?? "Rada",
    slug: config.slug ?? "rada-owner",
    android: {
      ...config.android,
      ...(googleServicesFile ? { googleServicesFile } : {}),
    },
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
