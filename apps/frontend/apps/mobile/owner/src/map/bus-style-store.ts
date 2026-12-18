import { forgetOnReinstall, settleInstall } from "@rada/native-runtime";
import * as SecureStore from "expo-secure-store";
import { useCallback, useEffect, useSyncExternalStore } from "react";

import { type BusStyle, type BusStyles, readBusStyles, withBusStyle } from "./bus-looks";

const KEY = "rada.owner.busLooks";
const options = { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY };

forgetOnReinstall(KEY);

let styles: BusStyles = {};
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

function publish(next: BusStyles) {
  styles = next;
  listeners.forEach((listener) => listener());
}

function load(): Promise<void> {
  loading ??= (async () => {
    await settleInstall();
    publish(readBusStyles(await SecureStore.getItemAsync(KEY, options)));
  })().catch(() => {
    loading = null;
  });

  return loading;
}

function subscribe(listener: () => void) {
  listeners.add(listener);

  return () => {
    listeners.delete(listener);
  };
}

/** How this phone draws each bus. The choice stays on this phone; it is never sent to the server. */
export function useBusStyles() {
  useEffect(() => {
    void load();
  }, []);
  const current = useSyncExternalStore(subscribe, () => styles);
  const choose = useCallback(async (vehicleId: string, style: BusStyle) => {
    await load();
    const next = withBusStyle(styles, vehicleId, style);
    publish(next);
    await SecureStore.setItemAsync(KEY, JSON.stringify(next), options);
  }, []);

  return { styles: current, choose };
}
