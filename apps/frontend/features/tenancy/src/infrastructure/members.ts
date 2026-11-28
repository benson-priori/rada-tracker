import type { ApiTransport } from "@rada/api-client";
import {
  InviteAcceptInSchema,
  InviteInSchema,
  InviteSentOutSchema,
  InvitesOutSchema,
  type ListParams,
  MemberSetInSchema,
  MembershipOutSchema,
  MembersOutSchema,
  operationPath,
  VehicleMembersInSchema,
} from "@rada/contracts";
import { z } from "zod";

import { isInviteToken } from "../domain/invite";

export function createMembersGateway(http: ApiTransport) {
  return {
    async list(_params: ListParams = {}, signal?: AbortSignal) {
      const response = await http.request(
        operationPath("members"),
        MembersOutSchema,
        signal ? { signal } : {},
      );

      return { items: response.items, next_cursor: null };
    },
    invites: (signal?: AbortSignal) =>
      http.request(operationPath("invites"), InvitesOutSchema, signal ? { signal } : {}),
    setMember: (userId: string, role: string, vehicleScope: string[] | null) =>
      http.request(
        operationPath("memberSet", { userId: z.string().uuid().parse(userId) }),
        z.undefined(),
        {
          method: "PUT",
          body: MemberSetInSchema.parse({ role, vehicle_scope: vehicleScope }),
        },
      ),
    setVehicleMembers: (vehicleId: string, userIds: readonly string[]) =>
      http.request(
        operationPath("vehicleMembersSet", { vehicleId: z.string().uuid().parse(vehicleId) }),
        z.undefined(),
        {
          method: "PUT",
          body: VehicleMembersInSchema.parse({ user_ids: [...userIds] }),
        },
      ),
    removeMember: (userId: string) =>
      http.request(
        operationPath("memberRemove", { userId: z.string().uuid().parse(userId) }),
        z.undefined(),
        { method: "DELETE" },
      ),
    invite: (phone: string, role: string, vehicleScope: string[] | null) =>
      http.request(operationPath("inviteCreate"), InviteSentOutSchema, {
        method: "POST",
        body: InviteInSchema.parse({ phone, role, vehicle_scope: vehicleScope }),
      }),
    revokeInvite: (inviteId: string) =>
      http.request(
        operationPath("inviteRevoke", { inviteId: z.string().uuid().parse(inviteId) }),
        z.undefined(),
        { method: "DELETE" },
      ),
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
