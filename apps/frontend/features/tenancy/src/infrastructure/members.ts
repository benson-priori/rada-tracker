import type { ApiTransport } from "@rada/api-client";
import {
  boundedPage,
  InvitesOutSchema,
  type ListParams,
  MembersOutSchema,
  operationPath,
} from "@rada/contracts";

export function createMembersGateway(http: ApiTransport) {
  return {
    async list(_params: ListParams = {}, signal?: AbortSignal) {
      const response = await http.request(
        operationPath("members"),
        MembersOutSchema,
        signal ? { signal } : {},
      );

      return boundedPage(response.items, response.items.length);
    },
    invites: (signal?: AbortSignal) =>
      http.request(operationPath("invites"), InvitesOutSchema, signal ? { signal } : {}),
  };
}
