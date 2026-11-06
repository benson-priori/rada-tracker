"use client";

import type { Me } from "@rada/contracts";
import type { ReactNode } from "react";

import { Button } from "./index";
import { scopedPath } from "./navigation";
interface NavItem {
  label: string;
  href: string;
  permission: string | null;
}

export function PortalShell({
  kind,
  actor,
  section,
  nav,
  demo,
  onLogout,
  onTenant,
  children,
}: {
  kind: "owner" | "office";
  actor: Me;
  section: string;
  nav: readonly NavItem[];
  demo: boolean;
  onLogout: () => Promise<void>;
  onTenant: (id: string) => void;
  children: ReactNode;
}) {
  const visible = nav.filter(
    (item) => !item.permission || actor.permissions.includes(item.permission),
  );
  const scoped = (href: string) => scopedPath(href, actor.tenant_id);

  return (
    <div className="portal-layout">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="portal-sidebar">
        <a className="rada-brand" href={scoped("/dashboard")}>
          <i aria-hidden="true" />
          rada<span>{kind === "office" ? "Office" : "Fleet"}</span>
        </a>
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
          {visible.map((item, index) => (
            <a
              key={item.href}
              href={scoped(item.href)}
              aria-current={item.href === `/${section}` ? "page" : undefined}
            >
              <span className="nav-symbol" aria-hidden="true">
                {["◫", "▦", "⇄", "◎", "△", "▥", "⌖", "♧", "⚙"][index % 9]}
              </span>
              {item.label}
            </a>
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
          <div>
            <span className="status-dot" />
            {kind === "office" ? "Operations workspace" : "Fleet workspace"}
            <span className="topbar-divider" />
            Africa / Nairobi
          </div>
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
                window.location.assign(event.target.value);
              }}
            >
              {visible.map((item) => (
                <option key={item.href} value={scoped(item.href)}>
                  {item.label}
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
        <main id="main" className="portal-content">
          {children}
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
