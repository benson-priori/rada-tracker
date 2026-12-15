import type { PasswordLinkSentOut, UserOut } from "@rada/contracts";

/** Office onboards a fleet owner with contact details; the owner signs in with a 6-digit email code. The API
 *  normalises the phone number (0712…, 254712… or +254712…) and refuses one already registered. */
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
  /** Creates the account only: the password is set on the server with radactl. */
  createStaff(input: NewStaff): Promise<UserOut>;
  /** `staff_manage` and a fresh step-up. Any number of super admins, never none active. */
  setStaffRole(userId: string, role: StaffRole): Promise<void>;
  /** A fresh step-up. Gives an existing account one more kind, so one person can use the office and the owner
   * app. Owner access needs a phone on the account; `customers_edit` for owner, `staff_manage` for staff. */
  grantOwnerAccess(userId: string): Promise<void>;
  /** `staff_manage` and a fresh step-up. E.164, like +254712345678. */
  setStaffAlertPhone(userId: string, phone: string): Promise<void>;
  /** `staff_manage` and a fresh step-up. Emails a staff user without a password a single-use link to choose one. */
  sendStaffPasswordLink(userId: string): Promise<PasswordLinkSentOut>;
  createOwner(input: OnboardOwner): Promise<UserOut>;
  /** Behind a fresh step-up on the API: disabling signs the user out everywhere. */
  setStatus(userId: string, status: UserOut["status"]): Promise<void>;
}
