import { ApiError } from "@rada/api-client";
import type { DeviceCredentials, SessionTokens } from "@rada/contracts";

/** An enrollment bootstrap is never a native application session, even after a crash. */
export function canRestoreNativeSession(
  session: SessionTokens,
  device: DeviceCredentials | null,
): boolean {
  return session.pair.kind === "mobile" && !session.locked && device !== null;
}

const UNUSABLE_DEVICE = new Set(["phone_locked", "invalid_device"]);

/** Whether a refused sign-in means the stored phone can never sign in again. A phone still waiting for the office
 *  (`phone_pending`) is kept. A locked phone (declined, retired when another phone was approved, or a PIN lockout)
 *  and one the API does not recognise (`invalid_device`) are forgotten, so the next code registers this phone again
 *  instead of failing forever. Any other failure, such as a wrong code or no network, keeps it. */
export function forgetsDevice(caught: unknown): boolean {
  return caught instanceof ApiError && UNUSABLE_DEVICE.has(caught.code);
}
