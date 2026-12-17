"use client";

import { can, OWNER_NAV } from "@rada/access";
import type { Me } from "@rada/contracts";
import { isOperationAvailable } from "@rada/contracts";
import { createDemoTransport, demoActor } from "@rada/demo-data";
import { Button, EmptyState, isWorkspaceSection, Spinner } from "@rada/ui-web";
import { ErrorNotice, LoginCard, PortalShell, useWebSession } from "@rada/ui-web/client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ComponentType, lazy, type ReactNode, Suspense, useMemo } from "react";

import { createOwnerServices, type OwnerServices } from "./services";
interface ScreenProps {
  services: OwnerServices;
  actor: Me;
  demo?: boolean;
}
const screens: Record<
  string,
  {
    permission: string | null;
    view: ComponentType<ScreenProps>;
  }
> = {
  dashboard: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/dashboard")),
  },
  fleet: {
    permission: "fleet_view",
    view: lazy(() =>
      import("./screens/resources").then((module) => ({
        default: module.FleetScreen,
      })),
    ),
  },
  trips: {
    permission: "fleet_view",
    view: lazy(() =>
      import("./screens/resources").then((module) => ({
        default: module.TripsScreen,
      })),
    ),
  },
  money: {
    permission: "payments_view",
    view: lazy(() => import("./screens/money")),
  },
  alerts: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/alerts")),
  },
  reports: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/reports")),
  },
  "rules-preview": {
    permission: "fleet_view",
    view: lazy(() => import("./screens/rules-preview")),
  },
  zones: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/zones")),
  },
  "stage-names": {
    permission: "zones_edit",
    view: lazy(() => import("./screens/stage-names")),
  },
  team: {
    permission: "team_manage",
    view: lazy(() =>
      import("./screens/resources").then((module) => ({
        default: module.TeamScreen,
      })),
    ),
  },
  account: {
    permission: null,
    view: lazy(() => import("./screens/account")),
  },
  invite: {
    permission: null,
    view: lazy(() => import("./screens/invite")),
  },
  "ownership-transfers": {
    permission: null,
    view: lazy(() => import("./screens/ownership-transfer")),
  },
};

/** The workspace: session, shell and the section the address names. It lives in the layout above the catch-all page, so moving
 * between sections keeps it mounted and swaps only the screen; a path that is not a section renders the page's
 * not-found instead. */
export default function Portal({ children }: { children: ReactNode }) {
  const section = usePathname().split("/")[1] || "dashboard";
  const demo =
    process.env.NODE_ENV === "development" && process.env.NEXT_PUBLIC_DATA_MODE !== "live";
  const sampleActor = useMemo(() => (demo ? demoActor("owner") : undefined), [demo]);
  const session = useWebSession("owner_user", sampleActor);
  const transport = useMemo(
    () => (demo ? createDemoTransport("owner") : session.client),
    [demo, session.client],
  );
  const services = useMemo(() => createOwnerServices(transport), [transport]);
  if (!isWorkspaceSection(section)) {
    return children;
  }
  if (session.loading) {
    return (
      <div className="loading-area">
        <Spinner label="Opening your fleet" />
      </div>
    );
  }
  if (session.locked) {
    return (
      <EmptyState
        title="Sign-out is waiting to complete"
        detail="Your local workspace is locked. Reconnect to confirm that the session has been revoked."
        action={<Button onClick={() => void session.logout()}>Retry sign-out</Button>}
      />
    );
  }
  if (!session.actor) {
    return (
      <>
        {session.error ? <ErrorNotice error={session.error} /> : null}
        <LoginCard mode="owner" onComplete={session.reload} demo={demo} />
      </>
    );
  }
  const sectionOperations: Record<string, string> = {
    dashboard: "reports",
    fleet: "vehicles",
    trips: "trips",
    money: "hesabu",
    alerts: "alerts",
    reports: "reports",
    "rules-preview": "rulesPreview",
    zones: "zones",
    "stage-names": "stageSuggestions",
    team: "members",
    account: "profile",
    invite: "inviteAccept",
    "ownership-transfers": "myTransfers",
  };
  const available = (target: string) =>
    demo || isOperationAvailable(sectionOperations[target] ?? "");
  const screen = screens[section];
  const Screen = screen?.view;

  return (
    <PortalShell
      kind="owner"
      actor={session.actor}
      section={section}
      nav={OWNER_NAV.filter((item) => available(item.href.slice(1)))}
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
            demo={demo}
          />
        </Suspense>
      ) : (
        <EmptyState
          title={
            screen && !available(section)
              ? "This workflow is not available yet"
              : "This page is not available"
          }
          detail="Select an available section, or choose a business you have access to."
          action={
            <Link className="rada-button" href="/dashboard">
              Open overview
            </Link>
          }
        />
      )}
    </PortalShell>
  );
}
