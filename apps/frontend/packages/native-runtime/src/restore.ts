import type { DeviceCredentials, SessionTokens } from "@rada/contracts";

/** An enrollment bootstrap is never a native application session, even after a crash. */
export function canRestoreNativeSession(
  session: SessionTokens,
  device: DeviceCredentials | null,
): boolean {
  return session.pair.kind === "mobile" && !session.locked && device !== null;
}
