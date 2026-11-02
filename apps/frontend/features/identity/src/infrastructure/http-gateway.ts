import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import {
  AcceptedOutSchema,
  boundedPage,
  type ListParams,
  MeSchema,
  PhoneChangeInSchema,
  PhoneChangeOutSchema,
  PhoneVerifyInSchema,
  ProfileOutSchema,
  SessionsOutSchema,
  StepUpInSchema,
  StepUpOutSchema,
  type UserOut,
  UserOutSchema,
  UsersOutSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { IdentityGateway } from "../application/ports/gateway";

export function createIdentityGateway(http: ApiTransport): IdentityGateway {
  return {
    me: (signal?: AbortSignal) =>
      http.request(
        operationPath("me"),
        MeSchema,
        signal
          ? {
              signal,
            }
          : {},
      ),
    sessions: (signal?: AbortSignal) =>
      http.request(
        operationPath("sessions"),
        SessionsOutSchema,
        signal
          ? {
              signal,
            }
          : {},
      ),
    revoke: (sessionId: string) =>
      http.request(
        operationPath("revokeSession", {
          sessionId: z.string().uuid().parse(sessionId),
        }),
        z.undefined(),
        {
          method: "DELETE",
        },
      ),
    stepUpSend: () =>
      http.request(operationPath("stepUpSend"), AcceptedOutSchema, { method: "POST", body: {} }),
    stepUp: (method, code) =>
      http.request(operationPath("stepUp"), StepUpOutSchema, {
        method: "POST",
        body: StepUpInSchema.parse({ method, code }),
      }),
    profile: (signal?: AbortSignal) =>
      http.request(operationPath("profile"), ProfileOutSchema, signal ? { signal } : {}),
    phoneChange: (phone) =>
      http.request(operationPath("phoneChange"), PhoneChangeOutSchema, {
        method: "POST",
        body: PhoneChangeInSchema.parse({ phone: phone.trim() }),
      }),
    phoneVerify: (code) =>
      http.request(operationPath("phoneVerify"), ProfileOutSchema, {
        method: "POST",
        body: PhoneVerifyInSchema.parse({ code: code.trim() }),
      }),
    async staff(params: ListParams = {}, signal?: AbortSignal) {
      const limit = params.limit ?? 100;
      const result = await http.request(operationPath("staff"), UsersOutSchema, {
        query: { kind: "staff", limit, ...(params.q ? { q: params.q } : {}) },
        ...(signal ? { signal } : {}),
      });

      return boundedPage(result.items, limit);
    },
    technicians: (params: ListParams = {}, signal?: AbortSignal) =>
      usersOfKind("technician", params, signal),
    owners: (params: ListParams = {}, signal?: AbortSignal) =>
      usersOfKind("owner_user", params, signal),
    user: (userId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("user", { userId: z.string().uuid().parse(userId) }),
        UserOutSchema,
        signal ? { signal } : {},
      ),
  };

  async function usersOfKind(
    kind: UserOut["kind"],
    params: ListParams,
    signal: AbortSignal | undefined,
  ) {
    const limit = params.limit ?? 100;
    const result = await http.request(operationPath("staff"), UsersOutSchema, {
      query: {
        kind,
        limit,
        ...(params.q ? { q: params.q } : {}),
        ...(params.status ? { status: params.status } : {}),
      },
      ...(signal ? { signal } : {}),
    });

    return boundedPage(result.items, limit);
  }
}
