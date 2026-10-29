import { operationPath } from "@rada/contracts";
import { z } from "zod";
import { MeSchema, SessionsSchema, MemberSchema, pageSchema, pageQuery, type ListParams } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
export function createIdentityGateway(http: ApiTransport) {
  return {
    me: (signal?: AbortSignal) => http.request(operationPath("me"), MeSchema, signal ? {
      signal
    } : {}),
    sessions: (signal?: AbortSignal) => http.request(operationPath("sessions"), SessionsSchema, signal ? {
      signal
    } : {}),
    revoke: (sessionId: string) => http.request(operationPath("revokeSession", {
      sessionId: z.string().uuid().parse(sessionId)
    }), z.undefined(), {
      method: "DELETE"
    }),
    staff: (params: ListParams = {}, signal?: AbortSignal) => http.request(operationPath("staff"), pageSchema(MemberSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
