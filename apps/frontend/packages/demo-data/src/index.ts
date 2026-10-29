import { ApiError, type ApiRequest, type ApiTransport, type Decoder } from "@rada/api-client";
import { matchOperation, type Me, MeSchema, validateMutationBody } from "@rada/contracts";

import fixtures from "./fixtures.json";

export type DemoRole = "owner" | "office" | "technician";

export function demoActor(role: DemoRole): Me {
  return MeSchema.parse(fixtures.actors[role]);
}

/** Development fixture adapter. App hosts prevent this mode in production. */
export function createDemoTransport(role: DemoRole): ApiTransport {
  const data = JSON.parse(JSON.stringify(fixtures.data)) as Record<
    string,
    Record<string, unknown>[]
  >;
  const cashVersions = new Map<string, number>();
  const cashRecords = new Map<string, unknown>();

  return {
    async request<T>(path: string, decoder: Decoder<T>, request: ApiRequest = {}): Promise<T> {
      if (request.signal?.aborted) {
        throw Object.assign(new Error("Cancelled"), {
          name: "AbortError",
        });
      }
      const operation = matchOperation(request.method ?? "GET", path);
      if (!operation) {
        throw new ApiError(404, "not_found", "demo-reference");
      }
      let value: unknown;
      if (operation.key === "me") {
        value = demoActor(role);
      } else if (operation.key === "profile") {
        value = {
          user_id: demoActor(role).user_id,
          kind: demoActor(role).kind,
          name: "James Kamau",
          phone: "+254712345678",
          email: null,
          has_password: false,
          has_totp: false,
          cooling_until: null,
          created_at: "2026-10-01T08:00:00Z",
        };
      } else if (operation.key === "cashGet") {
        value = cashRecords.get(`${path}:${String(request.query?.operating_day)}`) ?? null;
      } else if (operation.key === "sessions") {
        value = {
          items: data.sessions ?? [],
        };
      } else if ((request.method ?? "GET") === "GET") {
        let records = data[operation.key] ?? [];
        if (operation.key === "staff" && request.query?.kind === "technician") {
          records = data.technicianUsers ?? [];
        }
        if (operation.key === "deviceCommands") {
          records = data.deviceCommands ?? [];
        }
        if (operation.key === "vehicleDays") {
          records = data.vehicleDays ?? [];
        }
        if (operation.key === "reports" && request.query?.to) {
          records = records.filter((row) => String(row.day) <= String(request.query?.to));
        }
        if (request.query?.imei) {
          records = records.filter((row) =>
            String(row.imei).startsWith(String(request.query?.imei)),
          );
        }
        if (operation.key === "reports" && request.query?.days) {
          records = records.slice(-Number(request.query.days));
        }
        if (operation.key === "jobChecks" || operation.key === "jobPhotosList") {
          records = records.filter((row) => row.job_id === path.split("/")[3]);
        }
        const search = String(request.query?.q ?? "").toLowerCase();
        if (search) {
          records = records.filter((row) =>
            Object.values(row).some(
              (item) => typeof item === "string" && item.toLowerCase().includes(search),
            ),
          );
        }
        if (request.query?.status) {
          records = records.filter((row) => row.status === request.query?.status);
        }
        const offset = Number(request.query?.cursor ?? 0);
        const limit = Math.min(100, Math.max(1, Number(request.query?.limit ?? 50)));
        value = {
          items: records.slice(offset, offset + limit),
          next_cursor: offset + limit < records.length ? String(offset + limit) : null,
        };
        if (operation.key === "vehicleDays") {
          const after = request.query?.after_plate;
          const remaining = after
            ? records.filter((row) => String(row.plate) > String(after))
            : records;
          const plates = [...new Set(remaining.map((row) => String(row.plate)))]
            .sort()
            .slice(0, limit);
          value = {
            items: remaining.filter((row) => plates.includes(String(row.plate))),
            after_plate: remaining.some((row) => String(row.plate) > (plates.at(-1) ?? ""))
              ? plates.at(-1)
              : null,
          };
        }
        if (operation.key === "jobStatus") {
          value = data.jobStatus?.[0];
        }
        if (operation.key === "jobGet") {
          value = data.jobs?.find((job) => job.id === path.split("/")[3]);
        }
      } else {
        const body =
          operation.key === "jobPhotos"
            ? {}
            : (validateMutationBody(operation, request.body) as Record<string, unknown>);
        const id = path.split("/").find((segment) => /^[0-9a-f-]{36}$/i.test(segment));
        if (operation.key === "acknowledgeAlert") {
          const alert = data.alerts?.find((item) => item.id === id);
          if (!alert) {
            throw new ApiError(404, "not_found");
          }
          alert.status = "acknowledged";
          alert.acknowledged_at = "2026-10-27T08:00:00Z";
          value = alert;
        } else if (operation.key === "cashHandin") {
          const key = `${path}:${String(body.operating_day)}`;
          const current = cashVersions.get(key) ?? 0;
          if (
            (current > 0 && body.version === null) ||
            (body.version !== null && body.version !== current)
          ) {
            throw new ApiError(409, "conflict");
          }
          const vehicle = data.vehicles?.find((item) => item.id === id);
          if (!vehicle) {
            throw new ApiError(404, "not_found");
          }
          cashVersions.set(key, current + 1);
          value = {
            ...fixtures.cashHandin,
            vehicle_id: id,
            plate: vehicle.plate,
            operating_day: body.operating_day,
            amount_cents: body.amount_cents,
            note: body.note,
            version: current + 1,
          };
          cashRecords.set(key, value);
        } else if (operation.key === "jobScan" || operation.key === "jobActivate") {
          const job = data.jobs?.find((item) => item.id === id);
          if (!job) {
            throw new ApiError(404, "not_found");
          }
          if (operation.key === "jobActivate" && job.status === "live") {
            return decoder.parse(job);
          }
          if (operation.key === "jobScan") {
            job.imei = body.imei;
            job.status = "checks_running";
          } else {
            if (
              ["power", "ignition", "gps", "sim"].some(
                (kind) =>
                  !data.jobChecks?.some(
                    (check) =>
                      check.job_id === id && check.kind === kind && check.result === "pass",
                  ),
              )
            ) {
              throw new ApiError(409, "checks_incomplete");
            }
            if (
              ["before", "after"].some(
                (kind) =>
                  !data.jobPhotosList?.some((photo) => photo.job_id === id && photo.kind === kind),
              )
            ) {
              throw new ApiError(409, "photos_missing");
            }
            job.status = "live";
          }
          value = job;
        } else if (operation.key === "jobCheckBegin") {
          const kind = path.split("/").at(-2);
          const check = data.jobChecks?.find((item) => item.kind === kind && item.job_id === id);
          if (check) {
            check.result = "pass";
          }
          value = {
            started_at: "2026-10-27T08:00:00Z",
          };
        } else if (operation.key === "jobPhonePosition") {
          value = {
            status: "accepted",
          };
        } else if (operation.key === "jobPhotos") {
          const kind = request.query?.kind;
          if (kind !== "before" && kind !== "after") {
            throw new ApiError(400, "invalid");
          }
          const serial = String((data.jobPhotosList?.length ?? 0) + 1).padStart(12, "0");
          value = {
            id: `00000000-0000-4000-8000-${serial}`,
            job_id: id,
            kind,
            storage_key: "demo-evidence",
            sha256: "0".repeat(64),
            bytes: 1024,
            content_type: "image/jpeg",
            at: "2026-10-27T08:00:00Z",
          };
          data.jobPhotosList = [...(data.jobPhotosList ?? []), value as Record<string, unknown>];
        } else if (operation.key === "revokeSession") {
          data.sessions = data.sessions?.filter((item) => item.session_id !== id) ?? [];
          value = undefined;
        } else {
          throw new ApiError(501, "demo_operation_unavailable");
        }
      }

      return decoder.parse(value);
    },
  };
}
