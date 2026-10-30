import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import {
  boundedPage,
  type ListParams,
  MeSchema,
  ProfileOutSchema,
  SessionsOutSchema,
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
    profile: (signal?: AbortSignal) =>
      http.request(operationPath("profile"), ProfileOutSchema, signal ? { signal } : {}),
    async staff(params: ListParams = {}, signal?: AbortSignal) {
      const limit = params.limit ?? 100;
      const result = await http.request(operationPath("staff"), UsersOutSchema, {
        query: { kind: "staff", limit, ...(params.q ? { q: params.q } : {}) },
        ...(signal ? { signal } : {}),
      });

      return boundedPage(result.items, limit);
    },
    async technicians(params: ListParams = {}, signal?: AbortSignal) {
      const limit = params.limit ?? 100;
      const result = await http.request(operationPath("staff"), UsersOutSchema, {
        query: { kind: "technician", limit, ...(params.q ? { q: params.q } : {}) },
        ...(signal ? { signal } : {}),
      });

      return boundedPage(result.items, limit);
    },
  };
}
