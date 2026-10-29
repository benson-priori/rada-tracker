"use client";

import { lazy, Suspense, useMemo, type ComponentType } from "react";
import { OWNER_NAV } from "@rada/access";
import { createDemoTransport, demoActor } from "@rada/demo-data";
import type { Me } from "@rada/contracts";
import { Button, EmptyState, Spinner } from "@rada/ui-web";
import { ErrorNotice, LoginCard, PortalShell, useWebSession } from "@rada/ui-web/client";
import { createOwnerServices, type OwnerServices } from "./services";
interface ScreenProps {
  services: OwnerServices;
  actor: Me;
}
const screens: Record<string, {
  permission: string;
  view: ComponentType<ScreenProps>;
}> = {
  dashboard: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/dashboard"))
  },
  fleet: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/resources").then(module => ({
      default: module.FleetScreen
    })))
  },
  trips: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/resources").then(module => ({
      default: module.TripsScreen
    })))
  },
  money: {
    permission: "payments_view",
    view: lazy(() => import("./screens/money"))
  },
  alerts: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/alerts"))
  },
  reports: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/reports"))
  },
  zones: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/resources").then(module => ({
      default: module.ZonesScreen
    })))
  },
  team: {
    permission: "team_manage",
    view: lazy(() => import("./screens/resources").then(module => ({
      default: module.TeamScreen
    })))
  },
  account: {
    permission: "fleet_view",
    view: lazy(() => import("./screens/account"))
  }
};
export default function Portal({
  section
}: {
  section: string;
}) {
  const demo = process.env.NODE_ENV === "development" && process.env.NEXT_PUBLIC_DATA_MODE !== "live";
  const sampleActor = useMemo(() => demo ? demoActor("owner") : undefined, [demo]);
  const session = useWebSession("owner_user", sampleActor);
  const transport = useMemo(() => demo ? createDemoTransport("owner") : session.client, [demo, session.client]);
  const services = useMemo(() => createOwnerServices(transport), [transport]);
  if (session.loading) return <div className="loading-area">
  <Spinner label="Opening your fleet" />
</div>;
  if (session.locked) return <EmptyState title="Sign-out is waiting to complete" detail="Your local workspace is locked. Reconnect to confirm that the session has been revoked." action={<Button onClick={() => void session.logout()}>Retry sign-out</Button>} />;
  if (!session.actor) return <>
  {session.error ? <ErrorNotice error={session.error} /> : null}
  <LoginCard mode="owner" onComplete={session.reload} demo={demo} />
</>;
  const screen = screens[section];
  const Screen = screen?.view;
  return <PortalShell kind="owner" actor={session.actor} section={section} nav={OWNER_NAV} demo={demo} onLogout={session.logout} onTenant={session.setTenantId}>
    {screen && Screen && session.actor.permissions.includes(screen.permission) ? <Suspense fallback={<div className="loading-area">
    <Spinner />
  </div>}>
    <Screen key={`${session.actor.user_id}:${session.actor.tenant_id}:${section}`} services={services} actor={session.actor} />
  </Suspense> : <EmptyState title="This page is not available" detail="Select an available section, or choose a business you have access to." action={<a className="rada-button" href="/dashboard">Open overview</a>} />}
  </PortalShell>;
}
