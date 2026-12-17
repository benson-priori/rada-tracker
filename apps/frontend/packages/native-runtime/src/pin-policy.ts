import { z } from "zod";

export interface PinPolicy {
  origin: string;
  host: string;
  pins: string[];
  expiresAt: number;
}

export const HTTPS_ORIGIN = /^(https:\/\/([a-z0-9.-]+)(?::\d+)?)(?:[/?#]|$)/i;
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
