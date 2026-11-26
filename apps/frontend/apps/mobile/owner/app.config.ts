import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import type { ConfigContext, ExpoConfig } from "expo/config";
import { withDangerousMod } from "expo/config-plugins";
import { z } from "zod";

const PROGUARD_RULES = `
# WorkManager / Room (androidx.startup InitializationProvider -> WorkDatabase_Impl)
-keep class * extends androidx.room.RoomDatabase { <init>(); }
-keep class androidx.work.** { *; }
-keep class androidx.room.** { *; }
-keep class androidx.startup.** { *; }
# react-native-ssl-public-key-pinning reflects NetworkingModule.customClientBuilder
-keepclassmembers class com.facebook.react.modules.network.NetworkingModule {
  static com.facebook.react.modules.network.NetworkingModule$CustomClientBuilder customClientBuilder;
}
`.trim();

function withAndroidProguardRules(config: ExpoConfig): ExpoConfig {
  return withDangerousMod(config, [
    "android",
    (mod) => {
      const file = join(mod.modRequest.platformProjectRoot, "app", "proguard-rules.pro");
      const current = readFileSync(file, "utf8");
      if (
        !current.includes("androidx.work.impl") &&
        !current.includes("androidx.room.RoomDatabase")
      ) {
        writeFileSync(file, `${current.trimEnd()}\n\n${PROGUARD_RULES}\n`, "utf8");
      }

      return mod;
    },
  ]);
}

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

  return withAndroidProguardRules({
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
  });
};
