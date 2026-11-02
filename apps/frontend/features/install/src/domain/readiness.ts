import type { InstallJobPhoto } from "@rada/contracts";

import type { InstallJobCheck } from "./models";

export const INSTALL_CHECK_KINDS = ["power", "ignition", "gps", "sim"] as const;

export type InstallCheckKind = (typeof INSTALL_CHECK_KINDS)[number];

/** Display guidance only. The API rechecks current evidence atomically at activation. `checks` are the job's own. */
export function installationReadiness(
  jobId: string,
  checks: readonly InstallJobCheck[],
  photos: readonly InstallJobPhoto[],
) {
  const latest = new Map<string, InstallJobCheck>();
  for (const check of checks) {
    const previous = latest.get(check.kind);
    if (!previous || Date.parse(check.at) >= Date.parse(previous.at)) {
      latest.set(check.kind, check);
    }
  }
  const before = photos.some((photo) => photo.job_id === jobId && photo.kind === "before");
  const after = photos.some((photo) => photo.job_id === jobId && photo.kind === "after");
  const checksPassed = INSTALL_CHECK_KINDS.every((kind) => latest.get(kind)?.result === "pass");

  return {
    latest,
    before,
    after,
    ready: checksPassed && before && after,
  };
}
