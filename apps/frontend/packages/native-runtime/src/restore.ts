import { ApiError } from "@rada/api-client";
import type { DeviceCredentials, SessionTokens } from "@rada/contracts";

/** An enrollment bootstrap is never a native application session, even after a crash. */
export function canRestoreNativeSession(
  session: SessionTokens,
  device: DeviceCredentials | null,
): boolean {
  return session.pair.kind === "mobile" && !session.locked && device !== null;
}

export interface DeviceRefusal {
  error: unknown;
  forget: boolean;
}

/** The API answers `invalid_device` without saying why. A phone stored as waiting is still waiting for the office,
 *  so it is kept. A phone stored as active was retired (another phone was approved, or it was locked), so it is
 *  forgotten and the next code registers this phone again instead of failing forever. */
export function deviceRefusal(caught: unknown, device: DeviceCredentials): DeviceRefusal {
  if (!(caught instanceof ApiError) || caught.code !== "invalid_device") {
    return { error: caught, forget: false };
  }

  return device.status === "pending"
    ? {
        error: new ApiError(caught.status, "device_approval_pending", caught.requestId),
        forget: false,
      }
    : { error: new ApiError(caught.status, "device_retired", caught.requestId), forget: true };
}
