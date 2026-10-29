import { operationPath } from "@rada/contracts";
import { MemberSchema, pageSchema, pageQuery, type ListParams } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
export function createMembersGateway(http: ApiTransport) {
  return {
    list: (params: ListParams = {}, signal?: AbortSignal) => http.request(operationPath("members"), pageSchema(MemberSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
