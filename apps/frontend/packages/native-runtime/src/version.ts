import * as Application from "expo-application";

/** The installed app's version with its store build number, as "1.0.0 (9)"; null where the app has none. */
export function installedVersion(): string | null {
  const { nativeApplicationVersion: version, nativeBuildVersion: build } = Application;
  if (!version) {
    return null;
  }

  return build ? `${version} (${build})` : version;
}
