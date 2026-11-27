import type { MemberOut } from "@rada/contracts";

export interface VehicleMemberChoice {
  userId: string;
  name: string;
  role: string;
  belongs: boolean;
}

export interface VehicleMemberPicker {
  /** Members whose access is every vehicle. This screen shows them and leaves them alone. */
  everyVehicle: readonly MemberOut[];
  choices: readonly VehicleMemberChoice[];
}

/** An empty vehicle list means the member sees no vehicle. Only the vehicle-first route can set or clear it. */
export function seesNoVehicle(member: Pick<MemberOut, "vehicle_scope">): boolean {
  return member.vehicle_scope !== null && member.vehicle_scope.length === 0;
}

const samePlate = (left: string, right: string) =>
  left.trim().toUpperCase() === right.trim().toUpperCase();

/** A member with no vehicle list sees every vehicle; ticking vehicles for them would take that away. */
export function vehicleMemberPicker(
  members: readonly MemberOut[],
  plate: string,
): VehicleMemberPicker {
  return {
    everyVehicle: members.filter((member) => member.vehicle_scope === null),
    choices: members
      .filter((member) => member.vehicle_scope !== null)
      .map((member) => ({
        userId: member.user_id,
        name: member.name ?? "Account member",
        role: member.role,
        belongs: (member.vehicle_scope ?? []).some((scoped) => samePlate(scoped, plate)),
      })),
  };
}

/** The identifiers the API is sent: the ticked members only, never one who sees every vehicle. */
export function vehicleMemberIds(picker: VehicleMemberPicker, ticked: Iterable<string>): string[] {
  const wanted = new Set(ticked);

  return picker.choices
    .filter((choice) => wanted.has(choice.userId))
    .map((choice) => choice.userId);
}

export function vehicleMembersChanged(
  picker: VehicleMemberPicker,
  ticked: Iterable<string>,
): boolean {
  const chosen = new Set(vehicleMemberIds(picker, ticked));
  const before = picker.choices.filter((choice) => choice.belongs).map((choice) => choice.userId);

  return before.length !== chosen.size || before.some((userId) => !chosen.has(userId));
}
