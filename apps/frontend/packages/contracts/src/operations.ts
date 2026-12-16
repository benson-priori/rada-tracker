import { z } from "zod";

import * as generated from "./generated/api";
import { VehicleMembersInSchema, VehicleReassignInSchema } from "./generated/api";
import { ListParamsSchema } from "./pagination";
type Method = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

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
    path: "/live/positions",
    confirmed: false,
  },
  {
    key: "zones",
    method: "GET",
    path: "/fleet/zones",
    confirmed: true,
  },
  {
    key: "trips",
    method: "GET",
    path: "/trips",
    confirmed: false,
  },
  {
    key: "trip",
    method: "GET",
    path: "/trips/{tripId}",
    confirmed: false,
  },
  {
    key: "routeNorms",
    method: "GET",
    path: "/routes/{routeKey}/norms",
    confirmed: false,
  },
  {
    key: "liveTrips",
    method: "GET",
    path: "/live/trips",
    confirmed: false,
  },
  {
    key: "liveMap",
    method: "GET",
    path: "/live/map",
    confirmed: false,
  },
  {
    key: "liveStatus",
    method: "GET",
    path: "/live/status",
    confirmed: true,
  },
  {
    key: "liveLayers",
    method: "GET",
    path: "/live/layers",
    confirmed: true,
  },
  {
    key: "tripTrack",
    method: "GET",
    path: "/trips/{tripId}/track",
    confirmed: true,
  },
  {
    key: "rulesPreview",
    method: "GET",
    path: "/trips/rules-preview",
    confirmed: true,
  },
  {
    key: "rulesPreviewDay",
    method: "GET",
    path: "/trips/rules-preview/day",
    confirmed: true,
  },
  {
    key: "daySummary",
    method: "GET",
    path: "/reports/day-summary",
    confirmed: true,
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
    key: "alert",
    method: "GET",
    path: "/alerts/{alertId}",
    confirmed: false,
  },
  {
    key: "alertPreferences",
    method: "GET",
    path: "/me/alert-preferences",
    confirmed: false,
  },
  {
    key: "setAlertPreferences",
    method: "PUT",
    path: "/me/alert-preferences",
    confirmed: false,
  },
  {
    key: "alertRules",
    method: "GET",
    path: "/staff/alert-rules",
    confirmed: false,
  },
  {
    key: "setAlertRules",
    method: "PUT",
    path: "/staff/alert-rules",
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
    key: "assignPayment",
    method: "POST",
    path: "/payments/{paymentId}/assign",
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
    path: "/jobs",
    confirmed: true,
  },
  {
    key: "officeJobs",
    method: "GET",
    path: "/staff/jobs",
    confirmed: true,
  },
  {
    key: "jobGet",
    method: "GET",
    path: "/jobs/{jobId}",
    confirmed: true,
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
    path: "/jobs/{jobId}/scan",
    confirmed: true,
  },
  {
    key: "jobIdentify",
    method: "POST",
    path: "/jobs/{jobId}/identify",
    confirmed: true,
  },
  {
    key: "jobIdentifyReply",
    method: "GET",
    path: "/jobs/{jobId}/identify/{commandId}",
    confirmed: true,
  },
  {
    key: "jobStatus",
    method: "GET",
    path: "/jobs/{jobId}/device-status",
    confirmed: true,
  },
  {
    key: "jobPositions",
    method: "GET",
    path: "/jobs/{jobId}/positions",
    confirmed: true,
  },
  {
    key: "jobChecks",
    method: "GET",
    path: "/jobs/{jobId}/checks",
    confirmed: true,
  },
  {
    key: "jobCheckBegin",
    method: "POST",
    path: "/jobs/{jobId}/checks/{kind}/begin",
    confirmed: true,
  },
  {
    key: "jobCheckRun",
    method: "POST",
    path: "/jobs/{jobId}/checks/{kind}",
    confirmed: true,
  },
  {
    key: "jobActivate",
    method: "POST",
    path: "/jobs/{jobId}/activate",
    confirmed: true,
  },
  {
    key: "jobReturn",
    method: "POST",
    path: "/jobs/{jobId}/return",
    confirmed: true,
  },
  {
    key: "jobPhotos",
    method: "POST",
    path: "/jobs/{jobId}/photos",
    confirmed: true,
  },
  {
    key: "jobPhotosList",
    method: "GET",
    path: "/jobs/{jobId}/photos",
    confirmed: true,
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
    key: "createCustomer",
    method: "POST",
    path: "/staff/fleets",
    confirmed: false,
  },
  {
    key: "customer",
    method: "GET",
    path: "/staff/fleets/{tenantId}",
    confirmed: false,
  },
  {
    key: "updateCustomer",
    method: "PATCH",
    path: "/staff/fleets/{tenantId}",
    confirmed: false,
  },
  {
    key: "customerStatus",
    method: "POST",
    path: "/staff/fleets/{tenantId}/status",
    confirmed: false,
  },
  {
    key: "staff",
    method: "GET",
    path: "/staff/users",
    confirmed: false,
  },
  {
    key: "createUser",
    method: "POST",
    path: "/staff/users",
    confirmed: false,
  },
  {
    key: "user",
    method: "GET",
    path: "/staff/users/{userId}",
    confirmed: false,
  },
  {
    key: "userStatus",
    method: "POST",
    path: "/staff/users/{userId}/status",
    confirmed: false,
  },
  {
    key: "staffRole",
    method: "PUT",
    path: "/staff/users/{userId}/role",
    confirmed: false,
  },
  {
    key: "userRoleGrant",
    method: "POST",
    path: "/staff/users/{userId}/roles",
    confirmed: true,
  },
  {
    key: "staffPasswordLink",
    method: "POST",
    path: "/staff/users/{userId}/password-link",
    confirmed: true,
  },
  {
    key: "staffAlertPhone",
    method: "PUT",
    path: "/staff/users/{userId}/alert-phone",
    confirmed: false,
  },
  {
    key: "audit",
    method: "GET",
    path: "/staff/audit",
    confirmed: true,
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
    { key: "firstDays", method: "GET", path: "/reports/first-days", confirmed: true },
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
    { key: "device", method: "GET", path: "/staff/devices/{imei}", confirmed: true },
    { key: "stockAdd", method: "POST", path: "/staff/devices", confirmed: true },
    { key: "deviceAssign", method: "POST", path: "/staff/devices/{imei}/assign", confirmed: true },
    {
      key: "deviceCommissioned",
      method: "POST",
      path: "/staff/devices/{imei}/commissioned",
      confirmed: true,
    },
    {
      key: "quarantineClear",
      method: "POST",
      path: "/staff/devices/{imei}/quarantine/clear",
      confirmed: true,
    },
    { key: "staffVehicles", method: "GET", path: "/staff/vehicles", confirmed: true },
    {
      key: "vehicleReassign",
      method: "POST",
      path: "/staff/vehicles/{vehicleId}/reassign",
      confirmed: true,
    },
    {
      key: "vehicleMembersSet",
      method: "PUT",
      path: "/fleet/vehicles/{vehicleId}/members",
      confirmed: true,
    },
    { key: "invites", method: "GET", path: "/team/invites", confirmed: true },
    { key: "inviteAccept", method: "POST", path: "/invites/accept", confirmed: true },
    { key: "inviteCreate", method: "POST", path: "/team/invites", confirmed: true },
    { key: "inviteRevoke", method: "DELETE", path: "/team/invites/{inviteId}", confirmed: true },
    { key: "memberSet", method: "PUT", path: "/team/members/{userId}", confirmed: true },
    { key: "memberRemove", method: "DELETE", path: "/team/members/{userId}", confirmed: true },
    { key: "phoneChange", method: "POST", path: "/me/phone", confirmed: true },
    { key: "phoneVerify", method: "POST", path: "/me/phone/verify", confirmed: true },
    { key: "pushTokenSet", method: "PUT", path: "/me/push-token", confirmed: true },
    { key: "pushTokenClear", method: "DELETE", path: "/me/push-token", confirmed: true },
    { key: "areaName", method: "POST", path: "/fleet/zones", confirmed: true },
    { key: "zoneNames", method: "PUT", path: "/fleet/zones/{zoneId}/names", confirmed: true },
    { key: "zoneDraft", method: "GET", path: "/fleet/zones/draft", confirmed: true },
    { key: "zoneDraftOpen", method: "POST", path: "/fleet/zones/draft", confirmed: true },
    { key: "zoneAdd", method: "POST", path: "/fleet/zones/draft/zones", confirmed: true },
    {
      key: "zoneReplace",
      method: "PUT",
      path: "/fleet/zones/draft/zones/{zoneId}",
      confirmed: true,
    },
    {
      key: "zoneRemove",
      method: "DELETE",
      path: "/fleet/zones/draft/zones/{zoneId}",
      confirmed: true,
    },
    { key: "zonePublish", method: "POST", path: "/fleet/zones/draft/publish", confirmed: true },
    { key: "vehicleCreate", method: "POST", path: "/fleet/vehicles", confirmed: true },
    { key: "vehicle", method: "GET", path: "/fleet/vehicles/{vehicleId}", confirmed: true },
    { key: "vehicleUpdate", method: "PATCH", path: "/fleet/vehicles/{vehicleId}", confirmed: true },
    {
      key: "vehicleStatus",
      method: "POST",
      path: "/fleet/vehicles/{vehicleId}/status",
      confirmed: true,
    },
    {
      key: "vehicleTrackerLink",
      method: "PUT",
      path: "/fleet/vehicles/{vehicleId}/tracker",
      confirmed: true,
    },
    {
      key: "vehicleTrackerUnlink",
      method: "DELETE",
      path: "/fleet/vehicles/{vehicleId}/tracker",
      confirmed: true,
    },
    { key: "smsWordings", method: "GET", path: "/staff/sms-wordings", confirmed: true },
    {
      key: "smsWordingHistory",
      method: "GET",
      path: "/staff/sms-wordings/{wordingKey}/history",
      confirmed: true,
    },
    {
      key: "smsWordingSet",
      method: "PUT",
      path: "/staff/sms-wordings/{wordingKey}",
      confirmed: true,
    },
    {
      key: "noiseRuns",
      method: "GET",
      path: "/fleet/noise-runs",
      confirmed: true,
    },
    {
      key: "noiseVisibility",
      method: "GET",
      path: "/fleet/noise-runs/visibility",
      confirmed: true,
    },
    {
      key: "noiseVisibilitySet",
      method: "PUT",
      path: "/fleet/noise-runs/visibility",
      confirmed: true,
    },
    {
      key: "noisePlatform",
      method: "GET",
      path: "/staff/noise-visibility",
      confirmed: true,
    },
    {
      key: "noisePlatformSet",
      method: "PATCH",
      path: "/staff/noise-visibility",
      confirmed: true,
    },
    {
      key: "engineThresholds",
      method: "GET",
      path: "/staff/engine-thresholds",
      confirmed: true,
    },
    {
      key: "engineThresholdsSet",
      method: "PATCH",
      path: "/staff/engine-thresholds",
      confirmed: true,
    },
    {
      key: "noiseFleet",
      method: "GET",
      path: "/staff/noise-visibility/fleets/{tenantId}",
      confirmed: true,
    },
    {
      key: "noiseFleetSet",
      method: "PATCH",
      path: "/staff/noise-visibility/fleets/{tenantId}",
      confirmed: true,
    },
    {
      key: "smsWordingRevert",
      method: "POST",
      path: "/staff/sms-wordings/{wordingKey}/revert",
      confirmed: true,
    },
    { key: "transfersList", method: "GET", path: "/fleet/ownership-transfers", confirmed: true },
    { key: "transferStart", method: "POST", path: "/fleet/ownership-transfers", confirmed: true },
    {
      key: "transferCancel",
      method: "DELETE",
      path: "/fleet/ownership-transfers/{transferId}",
      confirmed: true,
    },
    { key: "myTransfers", method: "GET", path: "/me/ownership-transfers", confirmed: true },
    {
      key: "myTransferAccept",
      method: "POST",
      path: "/me/ownership-transfers/{transferId}/accept",
      confirmed: true,
    },
    {
      key: "myTransferDecline",
      method: "DELETE",
      path: "/me/ownership-transfers/{transferId}",
      confirmed: true,
    },
    {
      key: "staffTransfersList",
      method: "GET",
      path: "/staff/fleets/{tenantId}/ownership-transfers",
      confirmed: true,
    },
    {
      key: "staffTransferConfirm",
      method: "POST",
      path: "/staff/ownership-transfers/{transferId}/confirm",
      confirmed: true,
    },
    {
      key: "staffTransferCancel",
      method: "DELETE",
      path: "/staff/ownership-transfers/{transferId}",
      confirmed: true,
    },
    {
      key: "pendingPhones",
      method: "GET",
      path: "/staff/technician-phones/pending",
      confirmed: true,
    },
    {
      key: "phoneApprove",
      method: "POST",
      path: "/staff/technician-phones/{deviceId}/approve",
      confirmed: true,
    },
    {
      key: "pendingPhoneCount",
      method: "GET",
      path: "/staff/technician-phones/pending/count",
      confirmed: true,
    },
    {
      key: "phoneDecline",
      method: "POST",
      path: "/staff/technician-phones/{deviceId}/decline",
      confirmed: true,
    },
    {
      key: "phoneAutoApprovals",
      method: "GET",
      path: "/staff/technician-phones/auto-approvals",
      confirmed: true,
    },
    {
      key: "phoneAutoApprove",
      method: "PUT",
      path: "/staff/technician-phones/{userId}/auto-approve",
      confirmed: true,
    },
    {
      key: "phoneAutoApproveClear",
      method: "DELETE",
      path: "/staff/technician-phones/{userId}/auto-approve",
      confirmed: true,
    },
    { key: "deletionRequestOpen", method: "POST", path: "/me/deletion-request", confirmed: true },
    { key: "deletionRequestMine", method: "GET", path: "/me/deletion-request", confirmed: true },
    { key: "deletionRequests", method: "GET", path: "/staff/deletion-requests", confirmed: true },
    {
      key: "deletionRequestComplete",
      method: "POST",
      path: "/staff/deletion-requests/{requestId}/complete",
      confirmed: true,
    },
    {
      key: "deletionRequestDecline",
      method: "POST",
      path: "/staff/deletion-requests/{requestId}/decline",
      confirmed: true,
    },
    { key: "stageSuggestions", method: "GET", path: "/fleet/stage-suggestions", confirmed: true },
    { key: "stageSuggest", method: "POST", path: "/fleet/stage-suggestions", confirmed: true },
    {
      key: "stageSuggestionWithdraw",
      method: "POST",
      path: "/fleet/stage-suggestions/{suggestionId}/withdraw",
      confirmed: true,
    },
    {
      key: "stageCandidates",
      method: "GET",
      path: "/fleet/zones/{zoneId}/stage-candidates",
      confirmed: true,
    },
    {
      key: "staffStageSuggestions",
      method: "GET",
      path: "/staff/stage-suggestions",
      confirmed: true,
    },
    {
      key: "stageSuggestionApprove",
      method: "POST",
      path: "/staff/stage-suggestions/{suggestionId}/approve",
      confirmed: true,
    },
    {
      key: "stageSuggestionReject",
      method: "POST",
      path: "/staff/stage-suggestions/{suggestionId}/reject",
      confirmed: true,
    },
    { key: "stages", method: "GET", path: "/staff/stages", confirmed: true },
    { key: "stageCreate", method: "POST", path: "/staff/stages", confirmed: true },
    { key: "stage", method: "GET", path: "/staff/stages/{stageId}", confirmed: true },
    { key: "stageUpdate", method: "PUT", path: "/staff/stages/{stageId}", confirmed: true },
    { key: "stageStatus", method: "POST", path: "/staff/stages/{stageId}/status", confirmed: true },
    {
      key: "stageHistory",
      method: "GET",
      path: "/staff/stages/{stageId}/history",
      confirmed: true,
    },
    {
      key: "staffStageCandidates",
      method: "GET",
      path: "/staff/stage-candidates",
      confirmed: true,
    },
    { key: "stageSettings", method: "GET", path: "/staff/stage-settings", confirmed: true },
    { key: "stageSettingsSet", method: "PUT", path: "/staff/stage-settings", confirmed: true },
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
      : key === "wordingKey"
        ? "[a-z][a-z0-9_]*(?:[.][a-z0-9_]+)+"
        : key === "commandId"
          ? "[1-9][0-9]{0,17}"
          : key === "routeKey"
            ? "[a-z0-9-]{1,60}"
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
        method: z.enum(["email_code"]),
        code: z.string().regex(/^\d{6}$/),
      })
      .strict(),
    vehicleReassign: VehicleReassignInSchema,
    vehicleMembersSet: VehicleMembersInSchema,
  };

  return (bodies[operation.key] ?? empty).parse(body ?? {});
}
const pagedOperations = new Set([
  "vehicles",
  "alerts",
  "reports",
  "officeJobs",
  "installRequests",
  "technicians",
  "devices",
  "staffVehicles",
  "packages",
  "customers",
  "members",
  "staff",
  "audit",
  "telemetry",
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
