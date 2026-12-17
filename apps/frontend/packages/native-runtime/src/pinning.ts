import { useEffect, useMemo, useState } from "react";
import {
  addSslPinningErrorListener,
  initializeSslPinning,
  isSslPinningAvailable,
} from "react-native-ssl-public-key-pinning";

import { HTTPS_ORIGIN, type PinPolicy } from "./pin-policy";

export type NetworkTrust = "ok" | "update_due" | "pin_failed";

const UPDATE_WINDOW_MS = 30 * 86_400_000;

let pinning: { key: string; ready: Promise<void> } | null = null;

function ensurePinning(policy: PinPolicy): Promise<void> {
  const key = `${policy.host}|${policy.pins.join(",")}`;
  if (pinning?.key !== key) {
    pinning = {
      key,
      ready: isSslPinningAvailable()
        ? initializeSslPinning({
            [policy.host]: {
              includeSubdomains: false,
              publicKeyHashes: policy.pins,
            },
          })
        : Promise.reject(new Error("Certificate pinning is not available in this build")),
    };
  }

  return pinning.ready;
}

export function pinnedFetch(policy: PinPolicy | null): typeof fetch {
  return async (input, init) => {
    if (policy) {
      await ensurePinning(policy);
    }
    const response = await globalThis.fetch(input, init);
    if (policy && HTTPS_ORIGIN.exec(response.url)?.[1]?.toLowerCase() !== policy.origin) {
      throw new TypeError("The API answered from an unpinned origin");
    }

    return response;
  };
}

export function useNetworkTrust(policy: PinPolicy | null): NetworkTrust {
  const available = useMemo(() => !policy || isSslPinningAvailable(), [policy]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!policy || !available) {
      return;
    }
    const subscription = addSslPinningErrorListener((event) => {
      if (event.serverHostname.toLowerCase() === policy.host) {
        setFailed(true);
      }
    });

    return () => subscription.remove();
  }, [policy, available]);
  if (failed || !available) {
    return "pin_failed";
  }

  return policy && Date.now() >= policy.expiresAt - UPDATE_WINDOW_MS ? "update_due" : "ok";
}
