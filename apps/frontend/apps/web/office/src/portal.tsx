"use client";

import { can, OFFICE_NAV } from "@rada/access";
import { isOperationAvailable, type Me } from "@rada/contracts";
import { createDemoTransport, demoActor } from "@rada/demo-data";
import { Button, EmptyState, isWorkspaceSection, Spinner } from "@rada/ui-web";
import { ErrorNotice, LoginCard, PortalShell, useWebSession } from "@rada/ui-web/client";
import { usePathname } from "next/navigation";
import { type ComponentType, lazy, type ReactNode, Suspense, useMemo } from "react";

import type * as ResourceScreens from "./screens/resources";
import { createOfficeServices, type OfficeServices } from "./services";
import { useWaitingPhones } from "./use-waiting-phones";
import { waitingAlert } from "./waiting-phones";

const resource = <T extends keyof typeof ResourceScreens>(name: T) =>
  lazy(() =>
    import("./screens/resources").then((module) => ({
      default: module[name],
    })),
  );
const screens: Record<
  string,
  {
    permission: string | null;
    view: ComponentType<{
      services: OfficeServices;
      actor: Me;
    }>;
  }
> = {
  account: { permission: null, view: lazy(() => import("./screens/account")) },
  dashboard: {
    permission: "overview",
    view: resource("Overview"),
  },
  customers: {
    permission: "customers_view",
    view: resource("Customers"),
  },
  vehicles: {
    permission: "customers_view",
    view: lazy(() => import("./screens/vehicles")),
  },
  "stage-names": {
    permission: "stage_catalogue",
    view: lazy(() => import("./screens/stage-names")),
  },
  packages: {
    permission: "packages_view",
    view: resource("Packages"),
  },
  installations: {
    permission: "technicians_view",
    view: resource("Installations"),
  },
  devices: {
    permission: "inventory_view",
    view: resource("Devices"),
  },
  technicians: {
    permission: "technicians_view",
    view: resource("Technicians"),
  },
  staff: {
    permission: "staff_manage",
    view: resource("Staff"),
  },
  audit: {
    permission: "audit_view_all",
    view: resource("Audit"),
  },
  "sms-wordings": {
    permission: "platform_settings",
    view: lazy(() => import("./screens/sms-wordings")),
  },
  "noise-visibility": {
    permission: "platform_settings",
    view: lazy(() => import("./screens/noise-visibility")),
  },
  "alert-rules": {
    permission: "platform_settings",
    view: lazy(() => import("./screens/alert-rules")),
  },
  "engine-settings": {
    permission: "engine_thresholds",
    view: lazy(() => import("./screens/engine-settings")),
  },
};

/** The workspace: session, shell and the section the address names. It lives in the layout above the catch-all page, so moving
 * between sections keeps it mounted and swaps only the screen; a path that is not a section renders the page's
 * not-found instead. */
export default function Portal({ children }: { children: ReactNode }) {
  const section = usePathname().split("/")[1] || "dashboard";
  const demo =
    process.env.NODE_ENV === "development" && process.env.NEXT_PUBLIC_DATA_MODE !== "live";
  const sampleActor = useMemo(() => (demo ? demoActor("office") : undefined), [demo]);
  const session = useWebSession("staff", sampleActor);
  const transport = useMemo(
    () => (demo ? createDemoTransport("office") : session.client),
    [demo, session.client],
  );
  const services = useMemo(() => createOfficeServices(transport), [transport]);
  const waiting = useWaitingPhones(
    services.waitingPhones,
    can(session.actor, "technicians_view") && (demo || isOperationAvailable("pendingPhoneCount")),
  );
  if (!isWorkspaceSection(section)) {
    return children;
  }
  if (session.loading) {
    return (
      <div className="loading-area">
        <Spinner label="Opening Rada Office" />
      </div>
    );
  }
  if (session.locked) {
    return (
      <EmptyState
        title="Your workspace is locked"
        detail="Reconnect to finish signing out of this session."
        action={<Button onClick={() => void session.logout()}>Retry sign-out</Button>}
      />
    );
  }
  if (!session.actor) {
    return (
      <>
        {session.error ? <ErrorNotice error={session.error} /> : null}
        <LoginCard mode="office" onComplete={session.reload} demo={demo} />
      </>
    );
  }
  const sectionOperations: Record<string, string> = {
    account: "profile",
    dashboard: "customers",
    customers: "customers",
    vehicles: "staffVehicles",
    "stage-names": "staffStageSuggestions",
    packages: "packages",
    installations: "officeJobs",
    devices: "devices",
    technicians: "staff",
    staff: "staff",
    audit: "audit",
    "sms-wordings": "smsWordings",
    "noise-visibility": "noisePlatform",
    "alert-rules": "alertRules",
    "engine-settings": "engineThresholds",
  };
  const available = (target: string) =>
    demo || isOperationAvailable(sectionOperations[target] ?? "");
  const screen = screens[section];
  const Screen = screen?.view;

  return (
    <PortalShell
      kind="office"
      actor={session.actor}
      section={section}
      nav={OFFICE_NAV.filter((item) => available(item.href.slice(1))).map((item) =>
        item.href === "/technicians" ? { ...item, count: waiting } : item,
      )}
      alert={waiting && section !== "technicians" ? waitingAlert(waiting) : null}
      demo={demo}
      onLogout={session.logout}
      onTenant={session.setTenantId}
    >
      {screen &&
      Screen &&
      available(section) &&
      (!screen.permission || can(session.actor, screen.permission)) ? (
        <Suspense
          fallback={
            <div className="loading-area">
              <Spinner />
            </div>
          }
        >
          <Screen
            key={`${session.actor.user_id}:${session.actor.tenant_id}:${section}`}
            services={services}
            actor={session.actor}
          />
        </Suspense>
      ) : (
        <EmptyState
          title={
            screen && !available(section)
              ? "This workflow is not available yet"
              : "This section is not available"
          }
          detail="Your staff role determines which office sections you can open."
        />
      )}
    </PortalShell>
  );
}
