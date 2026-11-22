import type { UserOut } from "@rada/contracts";

/** Office onboards a fleet owner by phone; the owner then signs in with a code sent there. The API normalises the
 *  number (0712…, 254712… or +254712…) and refuses one already registered. */
export interface OnboardOwner {
  name: string;
  phone: string;
  email: string | null;
}

export interface NewStaff {
  name: string;
  phone: string | null;
  email: string;
  role: StaffRole;
}

export type StaffRole = "super" | "ops" | "finance" | "support";

export interface UserCommands {
  /** Creates the account only: the password and authenticator are set on the server with radactl. */
  createStaff(input: NewStaff): Promise<UserOut>;
  /** `staff_manage` and a fresh step-up. At most two super admins, never none active. */
  setStaffRole(userId: string, role: StaffRole): Promise<void>;
  /** `staff_manage` and a fresh step-up. E.164, like +254712345678. */
  setStaffAlertPhone(userId: string, phone: string): Promise<void>;
  createOwner(input: OnboardOwner): Promise<UserOut>;
  /** Behind a fresh step-up on the API: disabling signs the user out everywhere. */
  setStatus(userId: string, status: UserOut["status"]): Promise<void>;
}
