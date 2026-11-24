import { forgetOnReinstall } from "@rada/native-runtime";
import {
  AuthenticationType,
  hasHardwareAsync,
  isEnrolledAsync,
  supportedAuthenticationTypesAsync,
} from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

const PIN_KEY = "rada.owner.glance.pin";
const ON_KEY = "rada.owner.glance.on";
const OFFERED_KEY = "rada.owner.glance.offered";

const plain = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};

/** The PIN sits in the Keychain or Keystore behind the phone's own face or fingerprint check, on this phone only.
 *  The server still checks it, so a changed PIN or new fingerprints only turn this off. */
const guarded = {
  keychainAccessible: SecureStore.WHEN_PASSCODE_SET_THIS_DEVICE_ONLY,
  requireAuthentication: true,
  authenticationPrompt: "Sign in to Rada",
};

export interface GlanceSupport {
  available: boolean;
  label: string;
}

export type GlanceRead =
  { outcome: "pin"; pin: string } | { outcome: "cancelled" } | { outcome: "voided" };

forgetOnReinstall(PIN_KEY, ON_KEY, OFFERED_KEY);

export const glance = {
  async support(): Promise<GlanceSupport> {
    const [hardware, enrolled, types] = await Promise.all([
      hasHardwareAsync(),
      isEnrolledAsync(),
      supportedAuthenticationTypesAsync(),
    ]);
    const face = types.includes(AuthenticationType.FACIAL_RECOGNITION);

    return {
      available: hardware && enrolled && SecureStore.canUseBiometricAuthentication(),
      label: face ? (Platform.OS === "ios" ? "Face ID" : "Face unlock") : "Fingerprint",
    };
  },
  async isOn(): Promise<boolean> {
    return (await SecureStore.getItemAsync(ON_KEY, plain)) === "1";
  },
  async turnOn(pin: string): Promise<void> {
    await SecureStore.setItemAsync(PIN_KEY, pin, guarded);
    await SecureStore.setItemAsync(ON_KEY, "1", plain);
    await SecureStore.setItemAsync(OFFERED_KEY, "1", plain);
  },
  async turnOff(): Promise<void> {
    await SecureStore.deleteItemAsync(ON_KEY, plain);
    await SecureStore.deleteItemAsync(PIN_KEY, guarded);
  },
  /** Asks for the face or fingerprint and gives back the PIN. Both stores give back nothing, rather than failing, once
   *  the phone's faces or fingerprints change, so that turns this off and offers it again after the next PIN sign-in. */
  async pin(): Promise<GlanceRead> {
    let pin: string | null;
    try {
      pin = await SecureStore.getItemAsync(PIN_KEY, guarded);
    } catch {
      return { outcome: "cancelled" };
    }
    if (pin !== null) {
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
