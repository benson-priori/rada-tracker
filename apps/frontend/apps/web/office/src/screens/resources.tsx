"use client";

import { useCallback, useState } from "react";
import { Button, EmptyState, Metric, PageTitle, Panel, StatusPill } from "@rada/ui-web";
import { ErrorNotice, Modal, Records, useResource } from "@rada/ui-web/client";
import { formatDate, formatMoney, formatTime } from "@rada/format";
import type { Customer, ListParams } from "@rada/contracts";
import type { OfficeServices } from "../services";

export function Overview({
  services
}: {
  services: OfficeServices;
}) {
  const overdue = useResource(useCallback((signal: AbortSignal) => services.customers.list({
    status: "overdue",
    limit: 5
  }, signal), [services]));
  const requests = useResource(useCallback((signal: AbortSignal) => services.install.requests({
    limit: 5
  }, signal), [services]));
  
  return <>
    <PageTitle eyebrow="RADA OFFICE" title="Keep the business moving." description="Customer accounts, installations and the work that needs attention." />
    <div className="metric-grid">
      <Metric label="Workspace" value="Operations" hint="Your permitted staff actions" />
      <Metric label="Overdue accounts shown" value={overdue.data?.items.length ?? "—"} hint="Up to five accounts" />
      <Metric label="Installation requests shown" value={requests.data?.items.length ?? "—"} hint="Current page of requests" />
      <Metric label="Account access" value="Scoped" hint="Based on your assigned role" />
    </div>
    <div className="two-columns">
      <Panel>
        <div className="panel-heading">
          <div>
            <h2>Needs attention</h2>
            <span>Overdue customer accounts</span>
          </div>
          <a href="/customers">All customers →</a>
        </div>
        {overdue.error ? <ErrorNotice error={overdue.error} retry={overdue.reload} /> : overdue.data?.items.length ? overdue.data.items.map(customer => <article className="alert-row" key={customer.id}>
          <span className="alert-icon">!</span>
          <div>
            <h3>
              {customer.name}
            </h3>
            <p>
              {customer.contact_name ?? "Customer contact"} · {customer.vehicle_count} vehicles</p>
            <StatusPill status={customer.status} />
          </div>
        </article>) : <EmptyState title="No overdue accounts to show" detail="Accounts requiring a billing follow-up will appear here." />}
      </Panel>
      <Panel>
        <div className="panel-heading">
          <div>
            <h2>Installation desk</h2>
            <span>Owner requests for tracker fitting</span>
          </div>
          <a href="/installations">Open desk →</a>
        </div>
        {requests.error ? <ErrorNotice error={requests.error} retry={requests.reload} /> : requests.data?.items.slice(0, 4).map(request => <article className="alert-row" key={request.id}>
          <span className="alert-icon">↗</span>
          <div>
            <h3>
              {request.plate}
            </h3>
            <p>
              {request.notes ?? "No fitting notes"}
            </p>
            <StatusPill status={request.status} />
          </div>
        </article>)}
      </Panel>
    </div>
  </>;
}
export function Customers({
  services
}: {
  services: OfficeServices;
}) {
  const [selected, setSelected] = useState<Customer | null>(null);
  const load = useCallback((params: ListParams, signal: AbortSignal) => services.customers.list(params, signal), [services]);
  return <>
    <PageTitle eyebrow="CUSTOMERS" title="A clear view of every account." description="Find a customer and review their fleet, package and account status." />
    <Records title="Customer accounts" load={load} rowKey={row => row.id} columns={[{
      key: "name",
      label: "Customer",
      cell: row => <button type="button" className="text-button" onClick={() => setSelected(row)}>
        {row.name}
      </button>
    }, {
      key: "contact",
      label: "Contact",
      cell: row => <>
        {row.contact_name ?? "Not available"}
        <small>
          {row.phone_masked}
        </small>
      </>
    }, {
      key: "package",
      label: "Package",
      cell: row => row.package_code
    }, {
      key: "vehicles",
      label: "Vehicles",
      cell: row => row.vehicle_count
    }, {
      key: "status",
      label: "Status",
      cell: row => <StatusPill status={row.status} />
    }, {
      key: "joined",
      label: "Joined",
      cell: row => formatDate(row.created_at)
    }]} />
    {selected ? <Modal title={selected.name} onClose={() => setSelected(null)}>
      <dl className="detail-list">
        <div>
          <dt>Contact</dt>
          <dd>
            {selected.contact_name}
          </dd>
        </div>
        <div>
          <dt>Phone</dt>
          <dd>
            {selected.phone_masked}
          </dd>
        </div>
        <div>
          <dt>Package</dt>
          <dd>
            {selected.package_code}
          </dd>
        </div>
        <div>
          <dt>Vehicles</dt>
          <dd>
            {selected.vehicle_count}
          </dd>
        </div>
      </dl>
      <div className="form-actions">
        <Button onClick={() => setSelected(null)}>Done</Button>
      </div>
    </Modal> : null}
  </>;
}
export function Packages({
  services
}: {
  services: OfficeServices;
}) {
  const resource = useResource(useCallback((signal: AbortSignal) => services.packages.list({
    limit: 100
  }, signal), [services]));
  return <>
    <PageTitle eyebrow="PACKAGES" title="Simple packages. Clear terms." description="Current prices and scheduled terms for your service packages." />
    {resource.error ? <ErrorNotice error={resource.error} retry={resource.reload} /> : <div className="package-grid">
      {resource.data?.items.map(item => <Panel className="package-card" key={item.code}>
        <StatusPill status={item.active ? "active" : "inactive"} />
        <h2>
          {item.name}
        </h2>
        <div className="package-price">
          {formatMoney(item.price_cents)}
        </div>
        <small>per vehicle · {item.period_days ?? "—"} day period</small>
        <ul>
          {item.features.map(feature => <li key={feature}>
            {feature.replaceAll("_", " ")}
          </li>)}
        </ul>
        {item.next_from ? <p>Scheduled price: {formatMoney(item.next_price_cents)} from {formatDate(item.next_from)}
        </p> : null}
      </Panel>)}
    </div>}
  </>;
}
export function Devices({
  services
}: {
  services: OfficeServices;
}) {
  const load = useCallback((params: ListParams, signal: AbortSignal) => services.devices.list(params, signal), [services]);
  return <>
    <PageTitle eyebrow="TRACKERS & INVENTORY" title="Every device, in view." description="Review fitting status, last reports and quarantined devices." />
    <Records title="Tracker inventory" load={load} rowKey={row => row.imei} columns={[{
      key: "imei",
      label: "IMEI",
      cell: row => <strong>
        {row.imei}
      </strong>
    }, {
      key: "model",
      label: "Model",
      cell: row => row.model
    }, {
      key: "plate",
      label: "Vehicle",
      cell: row => row.plate ?? "Not fitted"
    }, {
      key: "status",
      label: "Inventory",
      cell: row => <StatusPill status={row.status} />
    }, {
      key: "online",
      label: "Connection",
      cell: row => <StatusPill status={row.quarantined ? "quarantined" : row.online ? "online" : "offline"} />
    }, {
      key: "seen",
      label: "Last report",
      cell: row => formatTime(row.last_seen)
    }]} />
  </>;
}
export function Installations({
  services
}: {
  services: OfficeServices;
}) {
  const load = useCallback((params: ListParams, signal: AbortSignal) => services.jobs.list(params, signal), [services]);
  return <>
    <PageTitle eyebrow="INSTALLATION DESK" title="From request to live tracker." description="Follow assigned jobs through fitting, live checks and activation." />
    <Records title="Installation jobs" load={load} rowKey={row => row.id} columns={[{
      key: "plate",
      label: "Vehicle",
      cell: row => <strong>
        {row.plate}
      </strong>
    }, {
      key: "when",
      label: "Scheduled",
      cell: row => `${formatDate(row.scheduled_for)} · ${formatTime(row.scheduled_for)}`
    }, {
      key: "device",
      label: "Tracker",
      cell: row => row.imei ?? "Not scanned yet"
    }, {
      key: "status",
      label: "Progress",
      cell: row => <StatusPill status={row.status} />
    }, {
      key: "active",
      label: "Activated",
      cell: row => formatDate(row.activated_at)
    }]} />
  </>;
}
export function Technicians({
  services
}: {
  services: OfficeServices;
}) {
  const load = useCallback((params: ListParams, signal: AbortSignal) => services.install.technicians(params, signal), [services]);
  return <>
    <PageTitle eyebrow="TECHNICIANS" title="The team in the field." description="Registered technicians, their device status and the fleets they may serve." />
    <Records title="Technicians" search={false} load={load} rowKey={row => row.user_id} columns={[{
      key: "name",
      label: "Technician",
      cell: row => <strong>
        {row.name ?? "Technician"}
      </strong>
    }, {
      key: "role",
      label: "Role",
      cell: row => row.role?.replaceAll("_", " ")
    }, {
      key: "employer",
      label: "Employer",
      cell: row => row.employer
    }, {
      key: "scope",
      label: "Fleet access",
      cell: row => row.fleets_allowed === null ? "All permitted fleets" : `${row.fleets_allowed.length} assigned fleets`
    }, {
      key: "device",
      label: "Phone",
      cell: row => <StatusPill status={row.has_device ? "active" : "pending"} />
    }, {
      key: "status",
      label: "Account",
      cell: row => <StatusPill status={row.active ? "active" : "inactive"} />
    }]} />
  </>;
}
export function Staff({
  services
}: {
  services: OfficeServices;
}) {
  const load = useCallback((params: ListParams, signal: AbortSignal) => services.identity.staff(params, signal), [services]);
  return <>
    <PageTitle eyebrow="STAFF" title="Office access, clearly assigned." description="Staff membership and assigned roles." />
    <Records title="Staff accounts" search={false} load={load} rowKey={row => row.user_id} columns={[{
      key: "name",
      label: "Person",
      cell: row => <strong>
        {row.name ?? "Staff member"}
      </strong>
    }, {
      key: "role",
      label: "Role",
      cell: row => row.role
    }, {
      key: "contact",
      label: "Contact",
      cell: row => row.phone_masked ?? "Not available"
    }, {
      key: "status",
      label: "Status",
      cell: row => <StatusPill status={row.status} />
    }]} />
  </>;
}
export function Audit({
  services
}: {
  services: OfficeServices;
}) {
  const load = useCallback((params: ListParams, signal: AbortSignal) => services.audit.list(params, signal), [services]);
  return <>
    <PageTitle eyebrow="ACTIVITY & AUDIT" title="A record you can follow." description="Review who changed what and when." />
    <Records title="Audit log" load={load} rowKey={row => row.id} columns={[{
      key: "at",
      label: "When",
      cell: row => `${formatDate(row.at)} · ${formatTime(row.at)}`
    }, {
      key: "actor",
      label: "Who",
      cell: row => row.actor_label
    }, {
      key: "action",
      label: "Action",
      cell: row => row.action.replaceAll("_", " ")
    }, {
      key: "subject",
      label: "Subject",
      cell: row => row.subject
    }, {
      key: "reference",
      label: "Reference",
      cell: row => row.request_id ?? "—"
    }]} />
  </>;
}
