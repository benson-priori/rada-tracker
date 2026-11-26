import { ApiError } from "@rada/api-client";

type Row = Record<string, unknown>;
type Query = Readonly<Record<string, string | number | boolean | null | undefined>>;

const KEYS = new Set(["jobIdentify", "jobIdentifyReply", "jobStatus", "jobPositions"]);
const FIX_EVERY_MS = 10_000;
const REACH_MS = 15 * 60_000;
const POSITIONS_PAGE = 500;
const NAIROBI_OFFSET_MS = 3 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

const iso = (ms: number) => new Date(ms).toISOString();

/** A parked tracker near Nairobi CBD whose ignition goes on for three minutes and off for three. */
function sampleFix(slot: number) {
  const ignition = slot % 36 < 18 ? 1 : 0;
  const time = slot * FIX_EVERY_MS;

  return {
    time: iso(time),
    lat: Number((-1.28333 + ((slot % 7) - 3) * 0.00001).toFixed(6)),
    lon: Number((36.81667 + ((slot % 5) - 2) * 0.00001).toFixed(6)),
    sats: 9 + (slot % 5),
    ignition,
    voltage_mv: ignition ? 14100 - (slot % 3) * 100 : 12500 + (slot % 3) * 50,
    received_at: iso(time + 1000),
    speed: 0,
  };
}

const sampleReply = (at: Date) => {
  const local = new Date(at.getTime() + NAIROBI_OFFSET_MS);
  const stamp = `${local.getUTCFullYear()}/${local.getUTCMonth() + 1}/${local.getUTCDate()} ${local.getUTCHours()}:${String(local.getUTCMinutes()).padStart(2, "0")}`;

  return `INI:${stamp} RTC:${stamp} RST:1 ERR:0 SR:0 BR:0 CF:0 FG:0 FL:0 TU:0/0 UT:0 SMS:0 NOGPS:0:0 GPS:3 SAT:11 RS:3 RF:0 SF:1 MD:0`;
};

/** A job scheduled for 09:00 Nairobi today, so the technician's date filters have something to find. */
export function sampleJobToday(template: Row, now: number): Row {
  const today = Math.floor((now + NAIROBI_OFFSET_MS) / DAY_MS) * DAY_MS - NAIROBI_OFFSET_MS;

  return {
    ...template,
    id: "00000000-0000-4000-8000-000000000402",
    plate: "KDM 618P",
    status: "scheduled",
    imei: null,
    scheduled_for: iso(today + 9 * 60 * 60 * 1000),
    started_at: null,
    activated_at: null,
    returned_at: null,
    return_reason: null,
    created_at: iso(today),
  };
}

/** `from` inclusive and `to` exclusive on `scheduled_for`, as `GET /jobs` and `GET /staff/jobs` bound it. */
export function scheduledWithin(records: Row[], query: Query): Row[] {
  const from = query.from ? Date.parse(String(query.from)) : -Infinity;
  const to = query.to ? Date.parse(String(query.to)) : Infinity;

  return records.filter((row) => {
    const at = Date.parse(String(row.scheduled_for));

    return at >= from && at < to;
  });
}

/** The technician's identify, live status and positions, answering under the API's gate: checks running, a unit scanned. */
export function createDemoInstall(
  jobs: () => Row[],
  statusTemplate: Row | undefined,
  now: () => number = Date.now,
) {
  const commands = new Map<number, { jobId: string; createdAt: number; polls: number }>();

  const gated = (path: string) => {
    const jobId = path.split("/")[2];
    const job = jobs().find((row) => row.id === jobId);
    if (!job) {
      throw new ApiError(404, "job_not_found");
    }
    if (job.status !== "checks_running") {
      throw new ApiError(409, "job_state");
    }
    if (!job.imei) {
      throw new ApiError(409, "job_no_device");
    }

    return job;
  };

  const identify = (job: Row) => {
    for (const [id, command] of commands) {
      if (command.jobId === job.id && command.polls < 2) {
        return { command_id: id };
      }
    }
    const id = commands.size + 1;
    commands.set(id, { jobId: String(job.id), createdAt: now(), polls: 0 });

    return { command_id: id };
  };

  const reply = (job: Row, path: string) => {
    const command = commands.get(Number(path.split("/")[4]));
    if (!command || command.jobId !== job.id) {
      throw new ApiError(404, "command_not_found");
    }
    command.polls += 1;
    const sent = command.polls >= 2;
    const answered = command.polls >= 3;

    return {
      status: answered ? "answered" : sent ? "sent" : "queued",
      response: answered ? sampleReply(new Date(command.createdAt)) : null,
      created_at: iso(command.createdAt),
      sent_at: sent ? iso(command.createdAt + 2000) : null,
      answered_at: answered ? iso(command.createdAt + 5000) : null,
    };
  };

  const lastSlot = () => Math.floor((now() - 2000) / FIX_EVERY_MS);

  const status = (job: Row) => {
    const latest = sampleFix(lastSlot());

    return {
      ...statusTemplate,
      ...latest,
      imei: job.imei,
      online: true,
      last_seen: latest.received_at,
      quarantined: false,
      sim_iccid: "8925402100000000018",
      at: iso(now()),
    };
  };

  const positions = (query: Query) => {
    const since = query.since ? Date.parse(String(query.since)) : -Infinity;
    const after = Math.max(since, now() - REACH_MS);
    const items = [];
    for (let slot = Math.floor(after / FIX_EVERY_MS) + 1; slot <= lastSlot(); slot += 1) {
      if (items.length === POSITIONS_PAGE) {
        break;
      }
      items.push(sampleFix(slot));
    }

    return { items };
  };

  return {
    handles: (key: string) => KEYS.has(key),
    respond(key: string, path: string, query: Query): unknown {
      const job = gated(path);
      if (key === "jobIdentify") {
        return identify(job);
      }
      if (key === "jobIdentifyReply") {
        return reply(job, path);
      }

      return key === "jobStatus" ? status(job) : positions(query);
    },
  };
}
