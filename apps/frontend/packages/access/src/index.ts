import type { ActorKind } from "@rada/contracts";

/** Display-only permission helpers. Every request is still authorized by the API. */
export const OWNER_NAV: ReadonlyArray<{
  label: string;
  href: string;
  permission: string | null;
}> = [
  {
    label: "Overview",
    href: "/dashboard",
    permission: "fleet_view",
  },
  {
    label: "Vehicles",
    href: "/fleet",
    permission: "fleet_view",
  },
  {
    label: "Trips",
    href: "/trips",
    permission: "fleet_view",
  },
  {
    label: "Payments",
    href: "/money",
    permission: "payments_view",
  },
  {
    label: "Alerts",
    href: "/alerts",
    permission: "fleet_view",
  },
  {
    label: "Reports",
    href: "/reports",
    permission: "fleet_view",
  },
  {
    label: "Rules preview",
    href: "/rules-preview",
    permission: "fleet_view",
  },
  {
    label: "Zones",
    href: "/zones",
    permission: "fleet_view",
  },
  {
    label: "Stage names",
    href: "/stage-names",
    permission: "zones_edit",
  },
  {
    label: "People",
    href: "/team",
    permission: "team_manage",
  },
  {
    label: "Account",
    href: "/account",
    permission: null,
  },
];

export const OFFICE_NAV: ReadonlyArray<{
  label: string;
  href: string;
  permission: string | null;
}> = [
  {
    label: "Overview",
    href: "/dashboard",
    permission: "overview",
  },
  {
    label: "Customers",
    href: "/customers",
    permission: "customers_view",
  },
  {
    label: "Vehicles",
    href: "/vehicles",
    permission: "vehicle_reassign",
  },
  {
    label: "Stage names",
    href: "/stage-names",
    permission: "stage_catalogue",
  },
  {
    label: "Packages",
    href: "/packages",
    permission: "packages_view",
  },
  {
    label: "Installations",
    href: "/installations",
    permission: "technicians_view",
  },
  {
    label: "Devices",
    href: "/devices",
    permission: "inventory_view",
  },
  {
    label: "Technicians",
    href: "/technicians",
    permission: "technicians_view",
  },
  {
    label: "Staff",
    href: "/staff",
    permission: "staff_manage",
  },
  {
    label: "Audit log",
    href: "/audit",
    permission: "audit_view_all",
  },
  {
    label: "SMS wordings",
    href: "/sms-wordings",
    permission: "platform_settings",
  },
  {
    label: "Other movements",
    href: "/noise-visibility",
    permission: "platform_settings",
  },
  {
    label: "Alert rules",
    href: "/alert-rules",
    permission: "platform_settings",
  },
  {
    label: "Trip engine settings",
    href: "/engine-settings",
    permission: "engine_thresholds",
  },
  { label: "Account", href: "/account", permission: null },
];

type Permitted = { readonly permissions: readonly string[] } | null | undefined;
type Kinded =
  | {
      readonly kind: ActorKind;
      readonly kinds?: readonly ActorKind[];
    }
  | null
  | undefined;

export function hasPermission(permissions: readonly string[], permission: string): boolean {
  return permissions.includes(permission);
}

/** Absent actor or absent permission denies. A null permission means any signed-in actor. */
export function can(actor: Permitted, permission: string | null | undefined): boolean {
  if (!permission) {
    return Boolean(actor);
  }

  return Boolean(actor) && hasPermission(actor?.permissions ?? [], permission);
}

/** Presentation only: hides staff actions reserved for a super admin. The API refuses them again. */
export function isSuperAdmin(actor: { readonly role: string | null } | null | undefined): boolean {
  return actor?.role === "super";
}

/** Every kind the actor holds; falls back to the scalar kind while an older API omits the list. */
export function actorKinds(actor: Kinded): readonly ActorKind[] {
  if (!actor) {
    return [];
  }

  return actor.kinds && actor.kinds.length > 0 ? actor.kinds : [actor.kind];
}

/** For a genuine choice of app surface only; use `can` for authorization. */
export function holdsKind(actor: Kinded, kind: ActorKind): boolean {
  return actorKinds(actor).includes(kind);
}
