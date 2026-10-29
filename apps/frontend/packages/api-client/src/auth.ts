import { z } from "zod";

import type { ApiTransport } from "./contracts";
import {
  AcceptedSchema,
  MeSchema,
  OtpSendInputSchema,
  OtpVerifyInputSchema,
  PendingStaffLoginSchema,
  StaffLoginInputSchema,
  StaffTotpInputSchema,
  TokenPairSchema,
} from "./schemas";

export class AuthApi {
  constructor(private readonly http: ApiTransport) {}
  sendOtp(phone: string) {
    return this.http.request("/auth/otp/send", AcceptedSchema, {
      method: "POST",
      body: OtpSendInputSchema.parse({
        phone,
      }),
    });
  }
  verifyOtp(
    phone: string,
    code: string,
    client: "web" | "mobile",
    device?: {
      device_id: string;
      device_secret: string;
    },
  ) {
    return this.http.request("/auth/otp/verify", TokenPairSchema, {
      method: "POST",
      body: OtpVerifyInputSchema.parse({
        phone,
        code,
        client,
        trusted: false,
        ...device,
      }),
    });
  }
  startStaffLogin(email: string, password: string) {
    const body = StaffLoginInputSchema.parse({
      email,
      password,
    });

    return this.http.request("/auth/staff/login", PendingStaffLoginSchema, {
      method: "POST",
      body,
    });
  }
  completeStaffLogin(loginToken: string, code: string) {
    return this.http.request("/auth/staff/totp", TokenPairSchema, {
      method: "POST",
      body: StaffTotpInputSchema.parse({
        login_token: loginToken,
        code,
      }),
    });
  }
  me(signal?: AbortSignal) {
    return this.http.request(
      "/me",
      MeSchema,
      signal
        ? {
            signal,
          }
        : {},
    );
  }
  revokeCurrentSession(sessionId: string) {
    return this.http.request(`/sessions/${z.string().uuid().parse(sessionId)}`, z.undefined(), {
      method: "DELETE",
    });
  }
}
