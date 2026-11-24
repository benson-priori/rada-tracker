import { useEffect, useMemo, useState } from "react";
import {
  addSslPinningErrorListener,
  initializeSslPinning,
  isSslPinningAvailable,
} from "react-native-ssl-public-key-pinning";
import { z } from "zod";

export type NetworkTrust = "ok" | "update_due" | "pin_failed";

export interface PinPolicy {
  origin: string;
  host: string;
  pins: string[];
  expiresAt: number;
}

const UPDATE_WINDOW_MS = 30 * 86_400_000;
const HTTPS_ORIGIN = /^(https:\/\/([a-z0-9.-]+)(?::\d+)?)(?:[/?#]|$)/i;
const DEV_LOCAL = /^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?(?:[/?#]|$)/i;

const PinsSchema = z
  .string()
  .transform((value) => [
    ...new Set(
      value
        .split(",")
        .map((pin) => pin.trim())
        .filter(Boolean),
    ),
  ])
  .pipe(z.array(z.string().regex(/^[A-Za-z0-9+/]{43}=$/)).min(2));

const ExpirySchema = z
  .string()
  .regex(/^\d{4}-\d{2}-\d{2}$/)
  .transform((value) => Date.parse(`${value}T00:00:00Z`))
  .pipe(z.number().int());

export function readPinPolicy(
  apiUrl: string,
  env: { pins: string | undefined; expiry: string | undefined },
  dev: boolean,
): PinPolicy | null {
  if (dev && DEV_LOCAL.test(apiUrl)) {
    return null;
  }
  const [, origin, host] = HTTPS_ORIGIN.exec(apiUrl) ?? [];
  if (!origin || !host) {
    throw new Error("EXPO_PUBLIC_API_BASE_URL must use HTTPS");
  }
  const pins = PinsSchema.safeParse(env.pins ?? "");
  const expiry = ExpirySchema.safeParse(env.expiry ?? "");
  if (!pins.success || !expiry.success) {
    throw new Error(
      "EXPO_PUBLIC_API_PINS needs two or more SPKI SHA-256 pins and EXPO_PUBLIC_API_PIN_EXPIRY a yyyy-MM-dd date",
    );
  }

  return {
    origin: origin.toLowerCase(),
    host: host.toLowerCase(),
    pins: pins.data,
    expiresAt: expiry.data,
  };
}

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
