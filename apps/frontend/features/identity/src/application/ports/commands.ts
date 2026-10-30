import type { UserOut } from "@rada/contracts";

/** Office onboards a fleet owner by phone; the owner then signs in with a code sent there. The API normalises the
 *  number (0712…, 254712… or +254712…) and refuses one already registered. */
export interface OnboardOwner {
  name: string;
  phone: string;
  email: string | null;
}

export interface UserCommands {
  createOwner(input: OnboardOwner): Promise<UserOut>;
  /** Behind a fresh step-up on the API: disabling signs the user out everywhere. */
  setStatus(userId: string, status: UserOut["status"]): Promise<void>;
}
