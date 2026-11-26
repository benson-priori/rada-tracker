import { apiQueries, type JobOut, ReturnInSchema } from "@rada/contracts";

export type { JobOut as InstallJob, JobCheckOut as InstallJobCheck } from "@rada/contracts";

/** The statuses `GET /jobs` filters on, as the API publishes them. */
export const INSTALL_JOB_STATUSES = apiQueries.jobs_list_jobs_get.shape.status.unwrap().options;

export type InstallJobStatus = (typeof INSTALL_JOB_STATUSES)[number];

const OPEN_STATUSES: ReadonlySet<string> = new Set<InstallJobStatus>([
  "scheduled",
  "checks_running",
]);

/** A visit the technician can still work on; a live, returned or cancelled job has ended. */
export const jobIsOpen = (job: Pick<JobOut, "status">) => OPEN_STATUSES.has(job.status);

/** The longest reason a returned job takes, as `ReturnIn` publishes it. */
export const RETURN_REASON_MAX = ReturnInSchema.shape.reason.maxLength ?? 200;
