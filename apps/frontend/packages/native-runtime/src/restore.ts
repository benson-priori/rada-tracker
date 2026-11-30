import { ApiError } from "@rada/api-client";
import type { DeviceCredentials, SessionTokens } from "@rada/contracts";

/** An enrollment bootstrap is never a native application session, even after a crash. */
export function canRestoreNativeSession(
  session: SessionTokens,
  device: DeviceCredentials | null,
): boolean {
  return session.pair.kind === "mobile" && !session.locked && device !== null;
}

/** Whether a failed re-read of the account leaves the person signed in. No answer, a server fault or a rate limit says
 *  nothing about the session, so a weak signal or a busy server never sends the owner back to the PIN pad; only a
 *  refusal does, and only once the stored session is gone (`useNativeSession` checks that as well). */
export function keepsSignedIn(caught: unknown): boolean {
  return (
    caught instanceof ApiError &&
    (caught.status === 429 || caught.status >= 500 || caught.outcome === "unavailable")
  );
}

const LOCAL_SWAPS = new Set(["session_changed", "logout_pending"]);

/** Whether a refused call means this phone's session has ended, so the app should re-read it and fall back to the PIN
 *  pad instead of showing "session expired" on every screen. The client's own 401s while it swaps in a new session
 *  or signs out are not that. */
export function endsSession(caught: unknown): boolean {
  return caught instanceof ApiError && caught.status === 401 && !LOCAL_SWAPS.has(caught.code);
}

const UNUSABLE_DEVICE = new Set(["phone_locked", "invalid_device"]);

/** Whether a refused sign-in means the stored phone can never sign in again. A phone still waiting for the office
 *  (`phone_pending`) is kept. A locked phone (declined, retired when another phone was approved, or a PIN lockout)
 *  and one the API does not recognise (`invalid_device`) are forgotten, so the next code registers this phone again
 *  instead of failing forever. Any other failure, such as a wrong code or no network, keeps it. */
export function forgetsDevice(caught: unknown): boolean {
  return caught instanceof ApiError && UNUSABLE_DEVICE.has(caught.code);
}
