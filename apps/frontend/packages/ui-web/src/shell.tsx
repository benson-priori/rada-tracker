"use client";

import { can } from "@rada/access";
import type { Me } from "@rada/contracts";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type ReactNode, useLayoutEffect, useRef, useState } from "react";

import { Button } from "./index";
import { NavIcon } from "./nav-icons";
import { scopedPath } from "./navigation";
import { PageTitleTargetContext } from "./page-title";
interface NavItem {
  label: string;
  href: string;
  permission: string | null;
  /** Work waiting in that section, shown beside its label when above zero. */
  count?: number;
}

/** Something waiting for the signed-in person, shown above every page with a link to where it is handled. */
export interface PortalAlert {
  text: string;
  href: string;
  action: string;
}

export function PortalShell({
  kind,
  actor,
  section,
  nav,
  demo,
  onLogout,
  onTenant,
  alert,
  children,
}: {
  kind: "owner" | "office";
  actor: Me;
  section: string;
  nav: readonly NavItem[];
  demo: boolean;
  onLogout: () => Promise<void>;
  onTenant: (id: string) => void;
  alert?: PortalAlert | null;
  children: ReactNode;
}) {
  const [pageTitleTarget, setPageTitleTarget] = useState<HTMLDivElement | null>(null);
  const visible = nav.filter((item) => !item.permission || can(actor, item.permission));
  const scoped = (href: string) => scopedPath(href, actor.tenant_id);
  const router = useRouter();
  const shownSection = useRef(section);
  useLayoutEffect(() => {
    if (shownSection.current !== section) {
      shownSection.current = section;
      window.scrollTo({ top: 0, behavior: "instant" });
    }
  }, [section]);

  return (
    <div className="portal-layout">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="portal-sidebar">
        <Link className="rada-brand" href={scoped("/dashboard")}>
          <i aria-hidden="true" />
          rada<span>{kind === "office" ? "Office" : "Fleet"}</span>
        </Link>
        <div className="sidebar-context">
          <span>{kind === "office" ? "WORKSPACE" : "YOUR BUSINESS"}</span>
          <strong>
            {kind === "office"
              ? "Rada Operations"
              : demo
                ? "Kawangware Line Partners"
                : "Your fleet"}
          </strong>
          <small>
            {kind === "office" ? "Business operations" : "Every vehicle. One clear view."}
          </small>
        </div>
        <nav aria-label="Main">
          {visible.map((item) => (
            <Link
              key={item.href}
              href={scoped(item.href)}
              aria-current={item.href === `/${section}` ? "page" : undefined}
            >
              <span className="nav-symbol" aria-hidden="true">
                <NavIcon href={item.href} />
              </span>
              {item.label}
              {item.count ? (
                <span className="nav-count" aria-label={`${item.count} waiting`}>
                  {item.count > 99 ? "99+" : item.count}
                </span>
              ) : null}
            </Link>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="avatar">{kind === "office" ? "RO" : "RF"}</span>
          <div>
            <strong>{actor.role?.replaceAll("_", " ") ?? "Account"}</strong>
            <small>{demo ? "Sample account" : "Signed in securely"}</small>
          </div>
        </div>
      </aside>
      <div className="portal-main">
        <header className="portal-topbar">
          <div className="portal-header-title" ref={setPageTitleTarget} />
          <div className="topbar-actions">
            {actor.memberships.length > 1 ? (
              <select
                aria-label="Select business"
                value={actor.tenant_id ?? ""}
                onChange={(event) => onTenant(event.target.value)}
              >
                <option value="" disabled>
                  Select business
                </option>
                {actor.memberships.map((membership, index) => (
                  <option key={membership.tenant_id} value={membership.tenant_id}>
                    Business {index + 1} · {membership.role}
                  </option>
                ))}
              </select>
            ) : null}
            <select
              className="mobile-nav-select"
              aria-label="Navigate"
              value={scoped(`/${section}`)}
              onChange={(event) => {
                router.push(event.target.value);
              }}
            >
              {visible.map((item) => (
                <option key={item.href} value={scoped(item.href)}>
                  {item.count ? `${item.label} (${item.count} waiting)` : item.label}
                </option>
              ))}
            </select>
            <Button className="ghost compact" onClick={() => void onLogout()}>
              {demo ? "Exit sample" : "Sign out"}
            </Button>
          </div>
        </header>
        {demo ? (
          <div className="demo-banner">
            <strong>Sample data</strong>
            <span>Explore the interface. Changes stay in this sample session.</span>
          </div>
        ) : null}
        {alert ? (
          <div className="portal-alert" role="status">
            <span>{alert.text}</span>
            <Link href={scoped(alert.href)}>{alert.action}</Link>
          </div>
        ) : null}
        <main id="main" className="portal-content">
          <PageTitleTargetContext.Provider value={pageTitleTarget}>
            {children}
          </PageTitleTargetContext.Provider>
        </main>
        <footer className="portal-footer">
          <span>Rada · clarity for every journey</span>
          <a
            href="https://www.openstreetmap.org/copyright"
            target="_blank"
            rel="noopener noreferrer"
          >
            Place names © OpenStreetMap contributors
          </a>
          <span>Dates and times in East Africa Time.</span>
        </footer>
      </div>
    </div>
  );
}
