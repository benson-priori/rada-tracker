import type { ApiTransport } from "@rada/api-client";
import { operationPath, PushTokenInSchema } from "@rada/contracts";
import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import * as SecureStore from "expo-secure-store";
import { useCallback, useEffect, useRef, useState } from "react";
import { Platform } from "react-native";
import { z } from "zod";

import { forgetOnReinstall } from "./install";

export type PushSupport = "ready" | "unavailable" | "not_configured";
export type PushStatus = Exclude<PushSupport, "ready"> | "off" | "on" | "denied";

export interface NativePush {
  status: PushStatus;
  busy: boolean;
  failed: boolean;
  setEnabled: (on: boolean) => Promise<void>;
}

export interface PushRegistration {
  readonly support: PushSupport;
  status(): Promise<PushStatus>;
  enable(): Promise<PushStatus>;
  disable(): Promise<void>;
  resume(force?: boolean): Promise<void>;
  release(): Promise<void>;
}

export interface PushTap {
  alertId: string;
  notice: string;
}

const CHANNEL = "default";
const RELEASE_DEADLINE_MS = 5_000;
const storageOptions = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};
const noContent = z.undefined();
const ProjectIdSchema = z.guid();
const ExtraSchema = z.object({
  eas: z.object({
    projectId: z.string(),
  }),
});
const TapDataSchema = z.object({
  alert_id: z.guid(),
});

function easProjectId(): string | null {
  const configured =
    Constants.easConfig?.projectId ??
    ExtraSchema.safeParse(Constants.expoConfig?.extra).data?.eas.projectId;
  const parsed = ProjectIdSchema.safeParse(configured);

  return parsed.success ? parsed.data : null;
}

/** Push is opt-in per phone: nothing here asks for permission unless `enable` is called. */
export function pushRegistration(
  name: string,
  http: ApiTransport,
  demo: boolean,
): PushRegistration {
  const projectId = demo || !Device.isDevice ? null : easProjectId();
  const support: PushSupport =
    demo || !Device.isDevice ? "unavailable" : projectId ? "ready" : "not_configured";
  const key = `${name}.push`;
  forgetOnReinstall(key);
  const optedIn = async () => (await SecureStore.getItemAsync(key, storageOptions)) === "on";
  const remember = (on: boolean) =>
    on
      ? SecureStore.setItemAsync(key, "on", storageOptions)
      : SecureStore.deleteItemAsync(key, storageOptions);
  const granted = async () => (await Notifications.getPermissionsAsync()).granted;
  // The token last accepted by the API, and the send in progress. Asking Expo for a token can itself make the push
  // token listener fire, which asked again: one phone sent over 1,200 PUTs in two minutes and was rate limited out of
  // the whole app. So a send never overlaps another, and one that would repeat what the API already holds is skipped.
  let lastSent: string | null = null;
  let sending: Promise<void> | null = null;
  const transmit = async () => {
    const token = await Notifications.getExpoPushTokenAsync({ projectId: projectId as string });
    if (token.data === lastSent) {
      return;
    }
    await http.request(operationPath("pushTokenSet"), noContent, {
      method: "PUT",
      body: PushTokenInSchema.parse({ token: token.data }),
    });
    lastSent = token.data;
  };
  const send = (): Promise<void> => {
    if (!projectId) {
      return Promise.reject(new Error("Push is not configured for this build"));
    }
    sending ??= transmit().finally(() => {
      sending = null;
    });

    return sending;
  };
  const clear = (request: { signal?: AbortSignal } = {}) =>
    http.request(operationPath("pushTokenClear"), noContent, { ...request, method: "DELETE" });

  return {
    support,
    async status() {
      if (support !== "ready") {
        return support;
      }
      if (!(await optedIn())) {
        return "off";
      }

      return (await granted()) ? "on" : "denied";
    },
    async enable() {
      if (support !== "ready") {
        return support;
      }
      if (Platform.OS === "android") {
        await Notifications.setNotificationChannelAsync(CHANNEL, {
          name: "Alerts",
          importance: Notifications.AndroidImportance.HIGH,
        });
      }
      const current = await Notifications.getPermissionsAsync();
      const allowed =
        current.granted ||
        (current.canAskAgain && (await Notifications.requestPermissionsAsync()).granted);
      if (!allowed) {
        return "denied";
      }
      await send();
      await remember(true);

      return "on";
    },
    async disable() {
      if (support !== "ready") {
        return;
      }
      await clear();
      lastSent = null;
      await remember(false);
    },
    async resume(force = true) {
      if (force) {
        lastSent = null;
      }
      if (support === "ready" && (await optedIn()) && (await granted())) {
        await send();
      }
    },
    async release() {
      if (support !== "ready" || !(await optedIn())) {
        return;
      }
      lastSent = null;
      await remember(false);
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), RELEASE_DEADLINE_MS);
      try {
        await clear({ signal: controller.signal });
      } catch {
        await Notifications.unregisterForNotificationsAsync().catch(() => undefined);
      } finally {
        clearTimeout(timer);
      }
    },
  };
}

export function useNativePush(registration: PushRegistration, account: string | null): NativePush {
  const [status, setStatus] = useState<PushStatus>(
    registration.support === "ready" ? "off" : registration.support,
  );
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const inFlight = useRef(false);
  useEffect(() => {
    if (registration.support !== "ready" || !account) {
      return;
    }
    let live = true;
    Notifications.setNotificationHandler({
      handleNotification: () =>
        Promise.resolve({
          shouldShowBanner: true,
          shouldShowList: true,
          shouldPlaySound: true,
          shouldSetBadge: false,
        }),
    });
    const resume = () => registration.resume().catch(() => undefined);
    void registration.status().then(
      (next) => {
        if (live) {
          setStatus(next);
        }
      },
      () => undefined,
    );
    void resume();
    // The listener also fires when asking Expo for the token, so it acts only on a device token it has not seen.
    let lastDevice: string | null = null;
    const subscription = Notifications.addPushTokenListener((token) => {
      const device = z.string().safeParse(token.data);
      if (!device.success || device.data === lastDevice) {
        return;
      }
      lastDevice = device.data;
      void registration.resume(false).catch(() => undefined);
    });

    return () => {
      live = false;
      subscription.remove();
    };
  }, [registration, account]);
  const setEnabled = useCallback(
    async (on: boolean) => {
      if (inFlight.current || registration.support !== "ready") {
        return;
      }
      inFlight.current = true;
      setBusy(true);
      setFailed(false);
      try {
        if (on) {
          setStatus(await registration.enable());
        } else {
          await registration.disable();
          setStatus("off");
        }
      } catch {
        setFailed(true);
        setStatus(await registration.status().catch(() => "off" as const));
      } finally {
        inFlight.current = false;
        setBusy(false);
      }
    },
    [registration],
  );

  return { status, busy, failed, setEnabled };
}

/** The alert id is the only thing read from a tapped notification; the app re-reads the alert itself. */
export function usePushTap(enabled: boolean): { tap: PushTap | null; done: () => void } {
  const response = Notifications.useLastNotificationResponse();
  const [handled, setHandled] = useState<string | null>(null);
  const notice = response?.notification.request.identifier ?? null;
  const alertId =
    enabled && response?.actionIdentifier === Notifications.DEFAULT_ACTION_IDENTIFIER
      ? (TapDataSchema.safeParse(response.notification.request.content.data).data?.alert_id ?? null)
      : null;
  const done = useCallback(() => {
    setHandled(notice);
    try {
      Notifications.clearLastNotificationResponse();
    } catch {
      return;
    }
  }, [notice]);

  return {
    tap: alertId && notice && notice !== handled ? { alertId, notice } : null,
    done,
  };
}
