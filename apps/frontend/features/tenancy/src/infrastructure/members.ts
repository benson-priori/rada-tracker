import type { ApiTransport } from "@rada/api-client";
import {
  boundedPage,
  InviteAcceptInSchema,
  InvitesOutSchema,
  type ListParams,
  MembershipOutSchema,
  MembersOutSchema,
  operationPath,
} from "@rada/contracts";

import { isInviteToken } from "../domain/invite";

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
    acceptInvite: (token: string) => {
      if (!isInviteToken(token)) {
        throw new Error("Invalid invitation token");
      }

      return http.request(operationPath("inviteAccept"), MembershipOutSchema, {
        method: "POST",
        body: InviteAcceptInSchema.parse({ token }),
      });
    },
  };
}
