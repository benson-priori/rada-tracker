import { forgetOnReinstall } from "@rada/native-runtime";
import {
  authenticateAsync,
  AuthenticationType,
  hasHardwareAsync,
  isEnrolledAsync,
  supportedAuthenticationTypesAsync,
} from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

import {
  type GlanceKind,
  glanceKind,
  type GlancePhone,
  type GlanceStore,
  glanceStore,
} from "./rules";

const PIN_KEY = "rada.owner.glance.pin";
const CHECKED_PIN_KEY = "rada.owner.glance.checked-pin";
const ON_KEY = "rada.owner.glance.on";
const OFFERED_KEY = "rada.owner.glance.offered";
const PROMPT = "Sign in to Rada";

const plain = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};

/** The PIN sits in the Keychain or Keystore behind the phone's own strong face or fingerprint check, on this phone
 *  only. The server still checks it, so a changed PIN or new faces or fingerprints only turn this off. */
const guarded = {
  keychainAccessible: SecureStore.WHEN_PASSCODE_SET_THIS_DEVICE_ONLY,
  requireAuthentication: true,
  authenticationPrompt: PROMPT,
};

/** The value under ON_KEY names the store that holds the PIN; "1" was written before there were two. */
const ON: Record<GlanceStore, string> = { guarded: "1", checked: "checked" };

export type GlanceRead =
  { outcome: "pin"; pin: string } | { outcome: "cancelled" } | { outcome: "voided" };

forgetOnReinstall(PIN_KEY, CHECKED_PIN_KEY, ON_KEY, OFFERED_KEY);

async function phone(): Promise<GlancePhone> {
  const types = await supportedAuthenticationTypesAsync();

  return {
    os: Platform.OS,
    face: types.includes(AuthenticationType.FACIAL_RECOGNITION),
    fingerprint: types.includes(AuthenticationType.FINGERPRINT),
  };
}

async function storeInUse(): Promise<GlanceStore | null> {
  const value = await SecureStore.getItemAsync(ON_KEY, plain);

  return value === ON.checked ? "checked" : value === ON.guarded ? "guarded" : null;
}

/** The new copy and its mark go first, so a phone that stops half way still opens with the store it names. */
async function keep(pin: string, store: GlanceStore): Promise<void> {
  if (store === "checked") {
    await SecureStore.setItemAsync(CHECKED_PIN_KEY, pin, plain);
    await SecureStore.setItemAsync(ON_KEY, ON.checked, plain);
    await SecureStore.deleteItemAsync(PIN_KEY, guarded);
  } else {
    await SecureStore.setItemAsync(PIN_KEY, pin, guarded);
    await SecureStore.setItemAsync(ON_KEY, ON.guarded, plain);
    await SecureStore.deleteItemAsync(CHECKED_PIN_KEY, plain);
  }
}

/** The app's own prompt for the checked store: any face or fingerprint the phone accepts, never the phone's PIN.
 *  A refused or cancelled prompt throws, as a cancelled Keychain read does. */
async function readChecked(): Promise<string | null> {
  const result = await authenticateAsync({
    promptMessage: PROMPT,
    cancelLabel: "Cancel",
    biometricsSecurityLevel: "weak",
    disableDeviceFallback: true,
    requireConfirmation: false,
  });
  if (!result.success) {
    throw new Error(result.error);
  }

  return SecureStore.getItemAsync(CHECKED_PIN_KEY, plain);
}

export const glance = {
  /** Whether this phone has a face or fingerprint enrolled and a store this phone's kind of check can open. */
  async available(): Promise<boolean> {
    const [hardware, enrolled, here] = await Promise.all([
      hasHardwareAsync(),
      isEnrolledAsync(),
      phone(),
    ]);

    return (
      hardware &&
      enrolled &&
      (glanceStore(here) === "checked" || SecureStore.canUseBiometricAuthentication())
    );
  },
  async kind(): Promise<GlanceKind> {
    return glanceKind(await phone());
  },
  async isOn(): Promise<boolean> {
    return (await storeInUse()) !== null;
  },
  async turnOn(pin: string): Promise<void> {
    await keep(pin, glanceStore(await phone()));
    await SecureStore.setItemAsync(OFFERED_KEY, "1", plain);
  },
  async turnOff(): Promise<void> {
    await SecureStore.deleteItemAsync(ON_KEY, plain);
    await SecureStore.deleteItemAsync(PIN_KEY, guarded);
    await SecureStore.deleteItemAsync(CHECKED_PIN_KEY, plain);
  },
  /** Asks for the face or fingerprint and gives back the PIN. The guarded store gives back nothing, rather than
   *  failing, once the phone's faces or fingerprints change, so that turns this off and offers it again after the
   *  next PIN sign-in. A PIN kept guarded on a phone that now uses the checked store moves there, so a phone whose
   *  fingerprint was set up before face unlock came takes the face from the next sign-in on. */
  async pin(): Promise<GlanceRead> {
    const store = await storeInUse();
    let pin: string | null;
    try {
      pin =
        store === "checked"
          ? await readChecked()
          : await SecureStore.getItemAsync(PIN_KEY, guarded);
    } catch {
      return { outcome: "cancelled" };
    }
    if (pin !== null) {
      if (store === "guarded" && glanceStore(await phone()) === "checked") {
        await keep(pin, "checked").catch(() => undefined);
      }

      return { outcome: "pin", pin };
    }
    await glance.turnOff();
    await SecureStore.deleteItemAsync(OFFERED_KEY, plain);

    return { outcome: "voided" };
  },
  async wasOffered(): Promise<boolean> {
    return (await SecureStore.getItemAsync(OFFERED_KEY, plain)) === "1";
  },
  async markOffered(): Promise<void> {
    await SecureStore.setItemAsync(OFFERED_KEY, "1", plain);
  },
};
