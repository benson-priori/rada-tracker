import type { TokenVault } from "@rada/api-client";
import { type DeviceCredentials, DeviceCredentialsSchema } from "@rada/contracts";
import * as SecureStore from "expo-secure-store";

import { forgetOnReinstall, settleInstall } from "./install";

const storageOptions = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};

export function nativeVault(name: string): TokenVault {
  forgetOnReinstall(`${name}.session`);

  return {
    async read() {
      await settleInstall();
      const raw = await SecureStore.getItemAsync(`${name}.session`, storageOptions);
      if (raw === null) {
        return null;
      }
      try {
        return JSON.parse(raw) as unknown;
      } catch {
        await SecureStore.deleteItemAsync(`${name}.session`);

        return null;
      }
    },
    async write(tokens) {
      await SecureStore.setItemAsync(`${name}.session`, JSON.stringify(tokens), storageOptions);
    },
    async clear() {
      await SecureStore.deleteItemAsync(`${name}.session`);
    },
  };
}

export function deviceVault(name: string) {
  forgetOnReinstall(`${name}.device`);

  return {
    async read(): Promise<DeviceCredentials | null> {
      await settleInstall();
      const raw = await SecureStore.getItemAsync(`${name}.device`, storageOptions);
      if (!raw) {
        return null;
      }
      try {
        return DeviceCredentialsSchema.parse(JSON.parse(raw));
      } catch {
        await SecureStore.deleteItemAsync(`${name}.device`);

        return null;
      }
    },
    async write(device: DeviceCredentials) {
      await SecureStore.setItemAsync(
        `${name}.device`,
        JSON.stringify(DeviceCredentialsSchema.parse(device)),
        storageOptions,
      );
    },
    async clear() {
      await SecureStore.deleteItemAsync(`${name}.device`);
    },
  };
}
