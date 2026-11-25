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
 * so it holds the path EAS wrote the file to. None of them is ever committed. An Android store or preview build without
 * google-services.json stops here instead of shipping push that cannot arrive. The Maps keys are optional: `extra`
 * records which platforms have one, and without it iOS draws Apple Maps and Android shows a notice in the map's place.
 */
export default ({ config }: ConfigContext): ExpoConfig => {
  const env = BuildEnvSchema.parse(process.env);
  const iosGoogleMapsApiKey = env.GOOGLE_MAPS_IOS_API_KEY;
  const androidGoogleMapsApiKey = env.GOOGLE_MAPS_ANDROID_API_KEY;
  const googleServicesFile = env.GOOGLE_SERVICES_JSON;
  const profile = env.EAS_BUILD_PROFILE;
  const platform = env.EAS_BUILD_PLATFORM;
  const needed: Record<string, string | undefined> =
    platform === "android" ? { GOOGLE_SERVICES_JSON: googleServicesFile } : {};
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
    extra: {
      ...config.extra,
      googleMaps: { ios: Boolean(iosGoogleMapsApiKey), android: Boolean(androidGoogleMapsApiKey) },
    },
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
