import { z } from "zod";

import type { ApiTransport } from "./contracts";
import {
  MeSchema,
  OtpSendInputSchema,
  OtpSentSchema,
  OtpVerifyInputSchema,
  StaffLoginInputSchema,
  StaffLoginStartSchema,
  StaffTotpInputSchema,
  TokenPairSchema,
} from "./schemas";

export class AuthApi {
  constructor(private readonly http: ApiTransport) {}
  sendOtp(email: string) {
    return this.http.request("/auth/otp/send", OtpSentSchema, {
      method: "POST",
      body: OtpSendInputSchema.parse({
        email,
      }),
    });
  }
  verifyOtp(
    email: string,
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
        email,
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

    return this.http.request("/auth/staff/login", StaffLoginStartSchema, {
      method: "POST",
      body,
    });
  }
  resendStaffLoginOtp(loginToken: string) {
    return this.http.request("/auth/staff/login/resend", OtpSentSchema, {
      method: "POST",
      body: {
        login_token: loginToken,
      },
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
