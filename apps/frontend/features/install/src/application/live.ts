import type { DeviceStatusOut, FixOut, JobPositionsOut } from "@rada/contracts";

import { JOB_POSITIONS_PAGE } from "../domain/live";

export interface TrackerLivePort {
  status(jobId: string, signal?: AbortSignal): Promise<DeviceStatusOut>;
  positions(jobId: string, since?: string, signal?: AbortSignal): Promise<JobPositionsOut>;
}

const MAX_POSITION_PAGES = 4;

/**
 * The unit's status and the fixes after `since`, oldest first. Full pages are followed on the last `time`, at most
 * four in one read; the API itself never reaches back more than 15 minutes.
 */
export async function readTrackerLive(
  port: TrackerLivePort,
  jobId: string,
  since: string | undefined,
  signal?: AbortSignal,
): Promise<{ status: DeviceStatusOut; fixes: FixOut[] }> {
  const status = await port.status(jobId, signal);
  const fixes: FixOut[] = [];
  let cursor = since;
  for (let page = 0; page < MAX_POSITION_PAGES; page += 1) {
    const { items } = await port.positions(jobId, cursor, signal);
    fixes.push(...items);
    if (items.length < JOB_POSITIONS_PAGE) {
      break;
    }
    cursor = items.at(-1)?.time;
  }

  return { status, fixes };
}
