import * as SecureStore from "expo-secure-store";
import { Platform, Settings } from "react-native";

const INSTALLED = "rada.installed";
const keys = new Set<string>();
let settled: Promise<void> | null = null;

/** Secure-store keys to drop when the app turns out to be a new install. */
export function forgetOnReinstall(...names: string[]): void {
  names.forEach((name) => keys.add(name));
}

/** The iOS Keychain keeps an app's items after the app is deleted, but the app's own settings go with it. With no
 *  install mark, everything kept from an earlier install is dropped before the first read, so a reinstall starts
 *  signed out. Android removes both with the app. */
export function settleInstall(): Promise<void> {
  settled ??= (async () => {
    if (Platform.OS !== "ios" || Settings.get(INSTALLED) === 1) {
      return;
    }
    await Promise.all([...keys].map((key) => SecureStore.deleteItemAsync(key)));
    Settings.set({ [INSTALLED]: 1 });
  })().catch((caught: unknown) => {
    settled = null;
    throw caught;
  });

  return settled;
}
