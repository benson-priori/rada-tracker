import { z } from "zod";

import { MinorUnits } from "./auth";
import * as generated from "./generated/api";
import { ListParamsSchema } from "./pagination";
type Method = "GET" | "POST" | "PUT" | "DELETE";

export interface OperationDefinition {
  key: string;
  method: Method;
  path: string;
  confirmed: boolean;
  operationId?: string;
  responseType?: "csv";
}

/** Confirmed means the HTTP route exists in the supplied backend snapshot. */
const bindings: readonly OperationDefinition[] = [
  {
    key: "me",
    method: "GET",
    path: "/me",
    confirmed: true,
  },
  {
    key: "sessions",
    method: "GET",
    path: "/sessions",
    confirmed: true,
  },
  {
    key: "revokeSession",
    method: "DELETE",
    path: "/sessions/{sessionId}",
    confirmed: true,
  },
  {
    key: "supportGrant",
    method: "POST",
    path: "/support-grants",
    confirmed: true,
  },
  {
    key: "endSupportGrant",
    method: "DELETE",
    path: "/support-grants/current",
    confirmed: true,
  },
  {
    key: "stepUpSend",
    method: "POST",
    path: "/auth/step-up/send",
    confirmed: true,
  },
  {
    key: "stepUp",
    method: "POST",
    path: "/auth/step-up",
    confirmed: true,
  },
  {
    key: "vehicles",
    method: "GET",
    path: "/fleet/vehicles",
    confirmed: false,
  },
  {
    key: "positions",
    method: "GET",
    path: "/fleet/positions/latest",
    confirmed: false,
  },
  {
    key: "zones",
    method: "GET",
    path: "/fleet/zones",
    confirmed: false,
  },
  {
    key: "trips",
    method: "GET",
    path: "/trips",
    confirmed: false,
  },
  {
    key: "alerts",
    method: "GET",
    path: "/alerts",
    confirmed: false,
  },
  {
    key: "acknowledgeAlert",
    method: "POST",
    path: "/alerts/{alertId}/acknowledge",
    confirmed: false,
  },
  {
    key: "hesabu",
    method: "GET",
    path: "/payments/hesabu",
    confirmed: false,
  },
  {
    key: "unmatched",
    method: "GET",
    path: "/payments/unmatched",
    confirmed: false,
  },
  {
    key: "cashHandin",
    method: "PUT",
    path: "/payments/vehicles/{vehicleId}/cash-handin",
    confirmed: false,
  },
  {
    key: "cashGet",
    method: "GET",
    path: "/payments/vehicles/{vehicleId}/cash-handin",
    confirmed: false,
  },
  {
    key: "reports",
    method: "GET",
    path: "/reports/fleet-days",
    confirmed: false,
  },
  {
    key: "jobs",
    method: "GET",
    path: "/install/jobs",
    confirmed: false,
  },
  {
    key: "jobGet",
    method: "GET",
    path: "/install/jobs/{jobId}",
    confirmed: false,
  },
  {
    key: "installRequests",
    method: "GET",
    path: "/install/requests",
    confirmed: false,
  },
  {
    key: "technicians",
    method: "GET",
    path: "/install/technicians",
    confirmed: false,
  },
  {
    key: "jobScan",
    method: "POST",
    path: "/install/jobs/{jobId}/scan",
    confirmed: false,
  },
  {
    key: "jobStatus",
    method: "GET",
    path: "/install/jobs/{jobId}/device-status",
    confirmed: false,
  },
  {
    key: "jobChecks",
    method: "GET",
    path: "/install/jobs/{jobId}/checks",
    confirmed: false,
  },
  {
    key: "jobCheckBegin",
    method: "POST",
    path: "/install/jobs/{jobId}/checks/{kind}/begin",
    confirmed: false,
  },
  {
    key: "jobActivate",
    method: "POST",
    path: "/install/jobs/{jobId}/activate",
    confirmed: false,
  },
  {
    key: "jobPhotos",
    method: "POST",
    path: "/install/jobs/{jobId}/photos",
    confirmed: false,
  },
  {
    key: "jobPhotosList",
    method: "GET",
    path: "/install/jobs/{jobId}/photos",
    confirmed: false,
  },
  {
    key: "jobPhonePosition",
    method: "POST",
    path: "/install/jobs/{jobId}/phone-position",
    confirmed: false,
  },
  {
    key: "devices",
    method: "GET",
    path: "/staff/devices",
    confirmed: false,
  },
  {
    key: "packages",
    method: "GET",
    path: "/billing/packages",
    confirmed: false,
  },
  {
    key: "customers",
    method: "GET",
    path: "/staff/fleets",
    confirmed: false,
  },
  {
    key: "members",
    method: "GET",
    path: "/team/members",
    confirmed: false,
  },
  {
    key: "staff",
    method: "GET",
    path: "/staff/users",
    confirmed: false,
  },
  {
    key: "audit",
    method: "GET",
    path: "/audit",
    confirmed: false,
  },
  {
    key: "telemetry",
    method: "GET",
    path: "/telemetry/latest",
    confirmed: false,
  },
];
const normalizePath = (path: string) => path.replace(/\{[^}]+\}/g, "{}");

export const operations: readonly OperationDefinition[] = (
  [
    ...bindings,
    { key: "profile", method: "GET", path: "/me/profile", confirmed: true },
    { key: "vehicleDays", method: "GET", path: "/reports/vehicle-days", confirmed: true },
    {
      key: "tripExport",
      method: "GET",
      path: "/reports/trips.csv",
      confirmed: true,
      responseType: "csv",
    },
    { key: "rejectedDevices", method: "GET", path: "/staff/devices/rejected", confirmed: true },
    {
      key: "deviceCommands",
      method: "GET",
      path: "/staff/devices/{imei}/commands",
      confirmed: true,
    },
    { key: "invites", method: "GET", path: "/team/invites", confirmed: true },
  ] satisfies OperationDefinition[]
).map((binding) => {
  const route = generated.apiRoutes.find(
    (route) =>
      route.method === binding.method && normalizePath(route.path) === normalizePath(binding.path),
  );

  return route ? { ...binding, confirmed: true, operationId: route.operationId } : binding;
});

export function isOperationAvailable(key: string): boolean {
  return operations.some((operation) => operation.key === key && operation.confirmed);
}

function schemaNamed(name: string): z.ZodType {
  const schema: unknown = Reflect.get(generated, `${name}Schema`);
  if (!(schema instanceof z.ZodType)) {
    throw new Error("Missing generated API validator");
  }

  return schema;
}

const parameter = (key: string) =>
  key === "imei"
    ? "[0-9]{15}"
    : key === "kind"
      ? "(?:power|ignition|gps|sim)"
      : "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}";

export function operationPath(key: string, params: Readonly<Record<string, string>> = {}): string {
  const operation = operations.find((item) => item.key === key);
  if (!operation) {
    throw new Error("Unknown API operation");
  }

  return operation.path.replace(/\{([a-zA-Z]+)\}/g, (_, name: string) => {
    const value = params[name];
    if (!value || !new RegExp(`^${parameter(name)}$`).test(value)) {
      throw new Error("Invalid operation parameter");
    }

    return encodeURIComponent(value);
  });
}

export function matchOperation(method: string, path: string): OperationDefinition | undefined {
  return operations.find(
    (item) =>
      item.method === method &&
      new RegExp(
        `^${item.path
          .split(/(\{[a-zA-Z]+\})/g)
          .map((part) => {
            const key = /^\{([a-zA-Z]+)\}$/.exec(part)?.[1];

            return key ? parameter(key) : part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
          })
          .join("")}$`,
      ).test(path),
  );
}

export function tripExportQuery(to: string, days: number) {
  return generated.apiQueries.trips_csv_reports_trips_csv_get.required().parse({ to, days });
}

export function tripExportFilename(to: string, days: number): string {
  const query = tripExportQuery(to, days);

  return `trips-${query.to}-${query.days}d.csv`;
}

export function validateMutationBody(operation: OperationDefinition, body: unknown): unknown {
  if (operation.operationId) {
    const route = generated.apiRoutes.find((route) => route.operationId === operation.operationId);

    return route?.body ? schemaNamed(route.body).parse(body) : z.strictObject({}).parse(body ?? {});
  }
  const empty = z.object({}).strict();
  const bodies: Record<string, z.ZodType> = {
    stepUp: z
      .object({
        method: z.enum(["sms_code", "totp"]),
        code: z.string().regex(/^\d{6}$/),
      })
      .strict(),
    cashHandin: z
      .object({
        operating_day: z.iso.date(),
        amount_cents: MinorUnits,
        note: z.string().max(200).nullable(),
        version: z.number().int().nonnegative().nullable(),
      })
      .strict(),
    jobScan: z
      .object({
        imei: z.string().regex(/^\d{15}$/),
      })
      .strict(),
    jobCheckBegin: z
      .object({
        restart: z.boolean(),
      })
      .strict(),
    jobPhonePosition: z
      .object({
        lat: z.number().min(-90).max(90),
        lon: z.number().min(-180).max(180),
        accuracy_m: z.number().positive().finite(),
      })
      .strict(),
  };

  return (bodies[operation.key] ?? empty).parse(body ?? {});
}
const pagedOperations = new Set([
  "vehicles",
  "positions",
  "zones",
  "trips",
  "alerts",
  "hesabu",
  "unmatched",
  "reports",
  "jobs",
  "installRequests",
  "technicians",
  "devices",
  "packages",
  "customers",
  "members",
  "staff",
  "audit",
  "telemetry",
  "jobChecks",
  "jobPhotosList",
]);

export function validateOperationQuery(
  operation: OperationDefinition,
  values: Readonly<Record<string, string>>,
): Record<string, string | number | boolean> {
  if (operation.operationId) {
    const schema =
      generated.apiQueries[operation.operationId as keyof typeof generated.apiQueries] ??
      z.strictObject({});

    return schema.parse(values) as Record<string, string | number | boolean>;
  }
  if (operation.key === "cashGet") {
    return z
      .object({
        operating_day: z.iso.date(),
      })
      .strict()
      .parse(values);
  }
  if (operation.key === "jobPhotos") {
    return z
      .object({
        kind: z.enum(["before", "after"]),
      })
      .strict()
      .parse(values);
  }
  if (!pagedOperations.has(operation.key)) {
    return z.object({}).strict().parse(values);
  }
  const parsed = ListParamsSchema.parse({
    ...values,
    ...(values.limit !== undefined
      ? {
          limit: Number(values.limit),
        }
      : {}),
    ...(values.days !== undefined
      ? {
          days: Number(values.days),
        }
      : {}),
  });

  return Object.fromEntries(
    Object.entries(parsed).filter(([, value]) => value !== undefined),
  ) as Record<string, string | number>;
}
