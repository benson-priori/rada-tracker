import type { ApiTransport } from "@rada/api-client";
import {
  type DeviceCredentials,
  PinResetInputSchema,
  PinResetSchema,
  PinSetInputSchema,
  PinStatusSchema,
  PinVerifyInputSchema,
  type TokenPair,
  TokenPairSchema,
} from "@rada/contracts";
import { z } from "zod";

/** The PIN routes, as owner-auth-hardening publishes them in packages/contracts. */
export const pinGateway = {
  async isSet(http: ApiTransport): Promise<boolean> {
    return (await http.request("/me/pin", PinStatusSchema)).set;
  },
  /** The first PIN, from the phone's own mobile session; a later change goes through `reset`. */
  async set(http: ApiTransport, pin: string): Promise<void> {
    await http.request("/me/pin", z.undefined(), {
      method: "PUT",
      body: PinSetInputSchema.parse({ pin }),
    });
  },
  verify(http: ApiTransport, device: DeviceCredentials, pin: string): Promise<TokenPair> {
    return http.request("/auth/pin/verify", TokenPairSchema, {
      method: "POST",
      body: PinVerifyInputSchema.parse({
        device_id: device.device_id,
        device_secret: device.device_secret,
        pin,
      }),
    });
  },
  async reset(
    http: ApiTransport,
    device: DeviceCredentials,
    code: string,
    pin: string,
  ): Promise<{ pair: TokenPair; othersSignedOut: number }> {
    const { others_signed_out: othersSignedOut, ...pair } = await http.request(
      "/auth/pin/reset",
      PinResetSchema,
      {
        method: "POST",
        body: PinResetInputSchema.parse({
          email: device.email,
          code,
          device_id: device.device_id,
          device_secret: device.device_secret,
          pin,
        }),
      },
    );

    return { pair, othersSignedOut };
  },
};
