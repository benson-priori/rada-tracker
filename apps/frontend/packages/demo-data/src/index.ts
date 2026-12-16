import { ApiError, type ApiRequest, type ApiTransport, type Decoder } from "@rada/api-client";
import { matchOperation, type Me, MeSchema, validateMutationBody } from "@rada/contracts";
import { operatingDay } from "@rada/format";

import { createDemoAlertRules } from "./alert-rules";
import { sampleDays } from "./days";
import fixtures from "./fixtures.json";
import { createDemoInstall, sampleJobToday, scheduledWithin } from "./install";
import { createDemoNoise } from "./noise";
import { createDemoStages } from "./stages";
import { createDemoThresholds } from "./thresholds";
import { createDemoZones } from "./zones";

export type DemoRole = "owner" | "office" | "technician";

const NUMBERED = new Set([
  "customers",
  "devices",
  "officeJobs",
  "pendingPhones",
  "staff",
  "staffVehicles",
  "unmatched",
  "vehicles",
]);

export function demoActor(role: DemoRole): Me {
  return MeSchema.parse(fixtures.actors[role]);
}

/** Development fixture adapter. App hosts prevent this mode in production. */
export function createDemoTransport(role: DemoRole, now: () => number = Date.now): ApiTransport {
  const data = JSON.parse(JSON.stringify(fixtures.data)) as Record<
    string,
    Record<string, unknown>[]
  >;
  const firstDay = String(data.reports?.[0]?.day);
  const cashVersions = new Map<string, number>();
  const cashRecords = new Map<string, unknown>();
  const zones = createDemoZones(data.zones ?? []);
  const stages = createDemoStages(
    () =>
      (zones.respond("zones", "/fleet/zones", {}) as { items: Record<string, unknown>[] }).items,
  );
  const noise = createDemoNoise();
  const thresholds = createDemoThresholds();
  const alertRules = createDemoAlertRules();
  if (role === "technician" && data.jobs?.[0]) {
    data.jobs = [...data.jobs, sampleJobToday(data.jobs[0], now())];
  }
  const install = createDemoInstall(() => data.jobs ?? [], data.jobStatus?.[0], now);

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
      const mutationBody = () =>
        (request.method ?? "GET") === "GET"
          ? {}
          : (validateMutationBody(operation, request.body) as Record<string, unknown>);
      let value: unknown;
      if (operation.key === "me") {
        value = demoActor(role);
      } else if (operation.key === "profile") {
        value = {
          user_id: demoActor(role).user_id,
          kind: demoActor(role).kind,
          kinds: demoActor(role).kinds,
          name: "James Kamau",
          phone: "+254712345678",
          email: role === "office" ? "office@example.invalid" : "james.kamau@example.invalid",
          has_password: role === "office",
          has_totp: false,
          cooling_until: null,
          created_at: "2026-10-01T08:00:00Z",
        };
      } else if (operation.key === "cashGet") {
        value = cashRecords.get(`${path}:${String(request.query?.day)}`) ?? null;
      } else if (operation.key === "trip") {
        const trip = data.trips?.find((item) => item.id === path.split("/")[2]);
        if (!trip) {
          throw new ApiError(404, "trip_not_found");
        }
        value = {
          route_key: "demo-route",
          checkpoints_passed: null,
          checkpoints_total: null,
          reasons: [],
          checkpoints: [],
          ...trip,
        };
      } else if (operation.key === "routeNorms") {
        const band = (
          start: number,
          end: number,
          trips: number,
          minutes: number,
          metres: number,
        ) => ({
          band_start_hour: start,
          band_end_hour: end,
          trips,
          duration_p25_s: (minutes - 6) * 60,
          duration_p50_s: minutes * 60,
          duration_p75_s: (minutes + 9) * 60,
          distance_p25_m: metres - 400,
          distance_p50_m: metres,
          distance_p75_m: metres + 700,
          distance_source: "odometer",
          computed_at: "2026-11-13T03:00:00Z",
        });
        value =
          path.split("/")[2] === "demo-route"
            ? { items: [band(5, 10, 14, 42, 18500), band(16, 20, 9, 55, 18900)] }
            : { items: [] };
      } else if (operation.key === "vehicle") {
        value = data.vehicles?.find((vehicle) => vehicle.id === path.split("/")[3]);
        if (!value) {
          throw new ApiError(404, "vehicle_not_found");
        }
      } else if (operation.key === "user") {
        value = [
          ...(data.staff ?? []),
          ...(data.technicianUsers ?? []),
          ...(data.ownerUsers ?? []),
        ].find((user) => user.id === path.split("/")[3]);
        if (!value) {
          throw new ApiError(404, "user_unknown");
        }
      } else if (operation.key === "customer") {
        value = data.customers?.find((fleet) => fleet.id === path.split("/")[3]);
        if (!value) {
          throw new ApiError(404, "tenant_not_found");
        }
      } else if (operation.key === "sessions") {
        value = {
          items: data.sessions ?? [],
        };
      } else if (operation.key === "pendingPhoneCount") {
        value = { total: (data.pendingPhones ?? []).length };
      } else if (operation.key === "firstDays") {
        value = { trips_from: firstDay, payments_from: firstDay, reports_from: firstDay };
      } else if (operation.key === "liveMap") {
        value = fixtures.liveMap;
      } else if (zones.handles(operation.key)) {
        value = zones.respond(operation.key, path, mutationBody());
      } else if (stages.handles(operation.key)) {
        value = stages.respond(operation.key, path, mutationBody(), request.query ?? {});
      } else if (noise.handles(operation.key)) {
        value = noise.respond(operation.key, path, mutationBody(), request.query ?? {});
      } else if (thresholds.handles(operation.key)) {
        value = thresholds.respond(operation.key, mutationBody(), request.query ?? {});
      } else if (alertRules.handles(operation.key)) {
        value = alertRules.respond(operation.key, mutationBody());
      } else if (install.handles(operation.key)) {
        mutationBody();
        value = install.respond(operation.key, path, request.query ?? {});
      } else if ((request.method ?? "GET") === "GET") {
        let records = data[operation.key] ?? [];
        if (operation.key === "staff" && request.query?.kind === "technician") {
          records = data.technicianUsers ?? [];
        }
        if (operation.key === "staff" && request.query?.kind === "owner_user") {
          records = data.ownerUsers ?? [];
        }
        if (operation.key === "deviceCommands") {
          records = data.deviceCommands ?? [];
        }
        if (operation.key === "staffVehicles") {
          records = (data.vehicles ?? []).map((vehicle) => ({
            ...vehicle,
            tenant_name:
              data.customers?.find((fleet) => fleet.id === vehicle.tenant_id)?.name ?? "",
          }));
        }
        if (operation.key === "vehicleDays") {
          records = sampleDays(
            data.vehicleDays ?? [],
            request.query ?? {},
            firstDay,
            operatingDay(new Date(now())),
          );
        }
        if (operation.key === "officeJobs") {
          records = data.jobs ?? [];
        }
        if (operation.key === "jobs" || operation.key === "officeJobs") {
          records = scheduledWithin(records, request.query ?? {});
        }
        if (operation.key === "jobs") {
          records = [...records].sort(
            (a, b) => Date.parse(String(a.scheduled_for)) - Date.parse(String(b.scheduled_for)),
          );
        }
        if (operation.key === "reports") {
          records = sampleDays(
            records,
            request.query ?? {},
            firstDay,
            operatingDay(new Date(now())),
          );
        }
        if (request.query?.imei) {
          records = records.filter((row) =>
            String(row.imei).startsWith(String(request.query?.imei)),
          );
        }
        if (operation.key === "jobChecks" || operation.key === "jobPhotosList") {
          records = records.filter((row) => row.job_id === path.split("/")[2]);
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
        const offset = Number(request.query?.offset ?? request.query?.cursor ?? 0);
        const limit = Math.min(100, Math.max(1, Number(request.query?.limit ?? 50)));
        value = {
          items: records.slice(offset, offset + limit),
          next_cursor: offset + limit < records.length ? String(offset + limit) : null,
          ...(NUMBERED.has(operation.key) ? { total: records.length } : {}),
        };
        if (operation.key === "reports") {
          value = { items: records };
        }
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
        if (operation.key === "hesabu") {
          value = {
            day: String(request.query?.day ?? operatingDay(new Date(now()))),
            items: records.slice(offset, offset + limit),
            total: records.length,
          };
        }
        if (operation.key === "trips") {
          const start = request.query?.before
            ? records.findIndex((row) => row.id === request.query?.before) + 1
            : 0;
          const page =
            start > 0 || !request.query?.before ? records.slice(start, start + limit) : [];
          value = {
            items: page,
            before: start + limit < records.length && page.length ? page.at(-1)?.id : null,
          };
        }
        if (operation.key === "audit") {
          const what = request.query?.what ? String(request.query.what) : "";
          const before = request.query?.before ? Number(request.query.before) : null;
          const matching = records.filter(
            (row) =>
              (!what ||
                (what.endsWith(".") ? String(row.what).startsWith(what) : row.what === what)) &&
              (before === null || Number(row.id) < before),
          );
          const page = matching.slice(0, limit);
          value = {
            items: page,
            before: matching.length > limit ? Number(page.at(-1)?.id) : null,
          };
        }
        if (operation.key === "jobGet") {
          value = data.jobs?.find((job) => job.id === path.split("/")[2]);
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
          const day = String(request.query?.day);
          const key = `${path}:${day}`;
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
            operating_day: day,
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
        } else if (operation.key === "jobReturn") {
          const job = data.jobs?.find((item) => item.id === id);
          if (!job) {
            throw new ApiError(404, "not_found");
          }
          if (job.status !== "returned") {
            if (job.status !== "scheduled" && job.status !== "checks_running") {
              throw new ApiError(409, "job_state");
            }
            job.status = "returned";
            job.return_reason = body.reason;
            job.returned_at = "2026-10-27T08:05:00Z";
          }
          value = job;
        } else if (operation.key === "jobCheckBegin") {
          value = {
            kind: path.split("/").at(-2),
            started_at: "2026-10-27T08:00:00Z",
            ends_at: "2026-10-27T08:02:00Z",
          };
        } else if (operation.key === "jobCheckRun") {
          const kind = path.split("/").at(-1);
          const check = data.jobChecks?.find((item) => item.kind === kind && item.job_id === id);
          if (check) {
            check.result = "pass";
          }
          value = {
            kind,
            result: "pass",
            reason: "demo",
            value: {},
            recorded: true,
            started_at: "2026-10-27T08:00:00Z",
            ends_at: "2026-10-27T08:02:00Z",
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
        } else if (operation.key === "assignPayment") {
          const payment = data.unmatched?.find((item) => item.id === id);
          if (!payment) {
            throw new ApiError(404, "payment_not_found");
          }
          const trip = data.trips?.find((item) => item.id === body.trip_id);
          if (!trip) {
            throw new ApiError(404, "trip_not_found");
          }
          data.unmatched = data.unmatched?.filter((item) => item !== payment) ?? [];
          value = {
            ...payment,
            state: "assigned",
            trip_id: trip.id,
            vehicle_id: trip.vehicle_id,
            plate: trip.plate,
          };
        } else if (operation.key === "createUser") {
          const phone = (typeof body.phone === "string" ? body.phone : "")
            .replace(/[\s-]/g, "")
            .replace(/^0(?=\d{9}$)/, "+254")
            .replace(/^254/, "+254");
          if (!/^\+254\d{9}$/.test(phone)) {
            throw new ApiError(400, "invalid");
          }
          const users = [
            ...(data.staff ?? []),
            ...(data.technicianUsers ?? []),
            ...(data.ownerUsers ?? []),
          ];
          if (users.some((user) => user.phone === phone)) {
            throw new ApiError(409, "phone_in_use");
          }
          value = {
            id: `00000000-0000-4000-8001-${String(users.length + 1).padStart(12, "0")}`,
            kind: body.kind,
            kinds: [body.kind],
            phone,
            email: body.email ?? null,
            name: body.name,
            role: null,
            status: "active",
            cooling_until: null,
            has_password: false,
            has_totp: false,
            created_at: "2026-10-27T08:00:00Z",
          };
          data.ownerUsers = [value as Record<string, unknown>, ...(data.ownerUsers ?? [])];
        } else if (operation.key === "createCustomer") {
          const owner = data.ownerUsers?.find(
            (user) => user.id === body.owner_user_id && user.status === "active",
          );
          if (!owner) {
            throw new ApiError(404, "user_unknown");
          }
          value = {
            id: `00000000-0000-4000-8002-${String((data.customers?.length ?? 0) + 1).padStart(12, "0")}`,
            kind: body.kind,
            name: body.name,
            status: "active",
            owner_user_id: owner.id,
            owner_name: owner.name ?? null,
            created_at: "2026-10-27T08:00:00Z",
          };
          data.customers = [value as Record<string, unknown>, ...(data.customers ?? [])];
        } else if (operation.key === "customerStatus" || operation.key === "userStatus") {
          const records =
            operation.key === "customerStatus"
              ? (data.customers ?? [])
              : [
                  ...(data.staff ?? []),
                  ...(data.technicianUsers ?? []),
                  ...(data.ownerUsers ?? []),
                ];
          const record = records.find((item) => item.id === id);
          if (!record) {
            throw new ApiError(
              404,
              operation.key === "customerStatus" ? "tenant_not_found" : "user_unknown",
            );
          }
          record.status = body.status;
          value = undefined;
        } else if (operation.key === "vehicleCreate") {
          const vehicle = {
            ...data.vehicles?.[0],
            id: crypto.randomUUID(),
            plate: String(body.plate).trim().toUpperCase(),
            model: body.model ?? null,
            seats: null,
            status: "active",
            current_imei: null,
            device_since: null,
            payment_target_ref: null,
            created_at: new Date().toISOString(),
          };
          data.vehicles = [...(data.vehicles ?? []), vehicle];
          value = vehicle;
        } else if (
          operation.key === "vehicleTrackerLink" ||
          operation.key === "vehicleTrackerUnlink"
        ) {
          const vehicle = data.vehicles?.find((item) => item.id === id);
          if (!vehicle) {
            throw new ApiError(404, "vehicle_not_found");
          }
          if (operation.key === "vehicleTrackerUnlink") {
            if (!vehicle.current_imei) {
              throw new ApiError(404, "not_found");
            }
            vehicle.current_imei = null;
            vehicle.device_since = null;
            value = undefined;
          } else {
            if (data.vehicles?.some((item) => item.id !== id && item.current_imei === body.imei)) {
              throw new ApiError(409, "device_in_use");
            }
            vehicle.current_imei = body.imei;
            vehicle.device_since = new Date().toISOString();
            value = vehicle;
          }
        } else if (operation.key === "memberSet" || operation.key === "memberRemove") {
          const member = data.members?.find((item) => item.user_id === id);
          if (!member) {
            throw new ApiError(404, "not_found");
          }
          if (member.role === "owner") {
            throw new ApiError(409, "owner_immutable");
          }
          if (operation.key === "memberRemove") {
            data.members = data.members?.filter((item) => item !== member) ?? [];
          } else {
            member.role = body.role;
            member.vehicle_scope = body.vehicle_scope ?? null;
          }
          value = undefined;
        } else if (operation.key === "inviteCreate") {
          const invite = {
            id: crypto.randomUUID(),
            phone: body.phone,
            role: body.role,
            vehicle_scope: body.vehicle_scope ?? null,
            invited_by: demoActor(role).user_id,
            expires_at: new Date(Date.now() + 7 * 24 * 60 * 60 * 1000).toISOString(),
            created_at: new Date().toISOString(),
          };
          data.invites = [
            invite,
            ...(data.invites ?? []).filter((item) => item.phone !== body.phone),
          ];
          value = { invite, sms: "sent" };
        } else if (operation.key === "inviteRevoke") {
          if (!data.invites?.some((item) => item.id === id)) {
            throw new ApiError(404, "not_found");
          }
          data.invites = data.invites.filter((item) => item.id !== id);
          value = undefined;
        } else if (operation.key === "vehicleUpdate" || operation.key === "vehicleStatus") {
          const vehicle = data.vehicles?.find((item) => item.id === id);
          if (!vehicle) {
            throw new ApiError(404, "vehicle_not_found");
          }
          if (operation.key === "vehicleStatus") {
            vehicle.status = body.status;
            if (body.status !== "active") {
              vehicle.current_imei = null;
              vehicle.device_since = null;
              vehicle.payment_target_ref = null;
            }
            value = undefined;
          } else {
            Object.assign(vehicle, body);
            value = vehicle;
          }
        } else if (operation.key === "vehicleReassign") {
          const vehicle = data.vehicles?.find((item) => item.id === id);
          if (!vehicle) {
            throw new ApiError(404, "vehicle_not_found");
          }
          const fleet = data.customers?.find((item) => item.id === body.to_tenant);
          if (!fleet) {
            throw new ApiError(404, "tenant_not_found");
          }
          if (fleet.status !== "active") {
            throw new ApiError(403, "tenant_inactive");
          }
          if (vehicle.tenant_id === fleet.id) {
            throw new ApiError(400, "same_tenant");
          }
          vehicle.tenant_id = fleet.id;
          vehicle.payment_target_kind = null;
          vehicle.payment_target_ref = null;
          value = {
            vehicle_id: vehicle.id,
            tenant_id: fleet.id,
            plate: vehicle.plate,
            current_imei: vehicle.current_imei ?? null,
          };
        } else if (operation.key === "vehicleMembersSet") {
          const vehicle = data.vehicles?.find((item) => item.id === id);
          if (!vehicle) {
            throw new ApiError(404, "vehicle_not_found");
          }
          const chosen = new Set(Array.isArray(body.user_ids) ? body.user_ids : []);
          for (const userId of chosen) {
            if (!data.members?.some((member) => member.user_id === userId)) {
              throw new ApiError(400, "member_unknown");
            }
          }
          for (const member of data.members ?? []) {
            if (!Array.isArray(member.vehicle_scope)) {
              continue;
            }
            const plates = new Set(member.vehicle_scope.map(String));
            if (chosen.has(member.user_id)) {
              plates.add(String(vehicle.plate));
            } else {
              plates.delete(String(vehicle.plate));
            }
            member.vehicle_scope = [...plates];
          }
          value = undefined;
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
