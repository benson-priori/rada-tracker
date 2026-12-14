"use client";

import { can } from "@rada/access";
import { auditActionLabel, auditActorLabel, auditDetails, auditTenantLabel } from "@rada/audit";
import type { FleetOut, ListParams, Me, TrackerOut, UserOut } from "@rada/contracts";
import { accountKindLabel, formatDate, formatMoney, formatTime } from "@rada/format";
import {
  Button,
  DetailList,
  EmptyState,
  Metric,
  NextIcon,
  PageTitle,
  Panel,
  Spinner,
  StatusPill,
} from "@rada/ui-web";
import { DataTable, ErrorNotice, Modal, Records, useResource } from "@rada/ui-web/client";
import Link from "next/link";
import { type ReactNode, useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { CustomerDetails } from "./customer-details";
import { DeletionQueuePanel } from "./deletion-queue";
import { fleetKindLabel, OnboardCustomer } from "./onboarding";
import { PhoneApprovalsPanel } from "./phone-approvals";
import { PhoneAutoApprovalsPanel } from "./phone-auto-approvals";
import { AddStaff, StaffActions } from "./staff-admin";
import { StockAdd } from "./stock-add";
import { TrackerDetails } from "./tracker-details";

export function Overview({ services }: { services: OfficeServices }) {
  const customers = useResource(
    useCallback((signal: AbortSignal) => services.customers.list({ limit: 5 }, signal), [services]),
  );
  const trackers = useResource(
    useCallback(
      (signal: AbortSignal) => services.devices.list({ limit: 5, status: "tamper" }, signal),
      [services],
    ),
  );

  return (
    <>
      <PageTitle
        eyebrow="RADA OFFICE"
        title="Keep the business moving."
        description="Customer accounts and trackers that need an operations review."
      />
      <div className="metric-grid">
        <Metric
          label="Customer accounts shown"
          value={customers.data?.items.length ?? "—"}
          hint="First five results, not the total"
        />
        <Metric
          label="Trackers needing attention"
          value={trackers.data?.items.length ?? "—"}
          hint="Up to five trackers flagged for tamper"
        />
        <Metric label="Workspace" value="Operations" hint="Actions follow your staff permissions" />
      </div>
      <div className="two-columns">
        <Panel>
          <div className="panel-heading">
            <h2>Customer accounts</h2>
            <Link href="/customers">
              All customers <NextIcon />
            </Link>
          </div>
          {customers.loading ? (
            <div className="loading-area">
              <Spinner />
            </div>
          ) : customers.error ? (
            <ErrorNotice error={customers.error} retry={customers.reload} />
          ) : !customers.data?.items.length ? (
            <EmptyState
              title="No customers yet"
              detail="Customers appear here once they are onboarded."
            />
          ) : (
            customers.data.items.map((customer) => (
              <article className="alert-row" key={customer.id}>
                <div>
                  <h3>{customer.owner_name ?? "Owner not set"}</h3>
                  <p>
                    {customer.name} · {fleetKindLabel(customer.kind)}
                  </p>
                  <StatusPill status={customer.status} />
                </div>
              </article>
            ))
          )}
        </Panel>
        <Panel>
          <div className="panel-heading">
            <h2>Tracker follow-up</h2>
            <Link href="/devices">
              Open inventory <NextIcon />
            </Link>
          </div>
          {trackers.loading ? (
            <div className="loading-area">
              <Spinner />
            </div>
          ) : trackers.error ? (
            <ErrorNotice error={trackers.error} retry={trackers.reload} />
          ) : trackers.data?.items.length ? (
            trackers.data.items.map((tracker) => (
              <article className="alert-row" key={tracker.imei}>
                <div>
                  <h3>{tracker.plate ?? tracker.imei}</h3>
                  <p>
                    {tracker.model} · {formatTime(tracker.last_seen)}
                  </p>
                  <StatusPill status={tracker.quarantined ? "quarantined" : tracker.status} />
                </div>
              </article>
            ))
          ) : (
            <EmptyState
              title="No tamper reports to show"
              detail="Review the inventory for connection and SIM status."
            />
          )}
        </Panel>
      </div>
    </>
  );
}

export function Customers({ services, actor }: { services: OfficeServices; actor: Me }) {
  const [selected, setSelected] = useState<FleetOut | null>(null);
  const [onboarding, setOnboarding] = useState(false);
  const [status, setStatus] = useState("");
  const [revision, setRevision] = useState(0);
  const canEdit = can(actor, "customers_edit");
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => {
      void revision;

      return services.customers.list({ ...params, ...(status ? { status } : {}) }, signal);
    },
    [services, status, revision],
  );
  const closed = (changed: boolean) => {
    setSelected(null);
    setOnboarding(false);
    if (changed) {
      setRevision((value) => value + 1);
    }
  };

  return (
    <>
      <PageTitle
        eyebrow="CUSTOMERS"
        title="A clear view of every account."
        description="Search customer fleets, onboard new ones and review their ownership and account status."
      >
        {canEdit ? <Button onClick={() => setOnboarding(true)}>Onboard customer</Button> : null}
      </PageTitle>
      <DeletionQueuePanel services={services} canDecide={canEdit} />
      <Records
        title="Customer accounts"
        paging="numbered"
        load={load}
        rowKey={(row) => row.id}
        searchMaxLength={120}
        toolbar={
          <label>
            Account status
            <select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">All statuses</option>
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
              <option value="closed">Closed</option>
            </select>
          </label>
        }
        columns={[
          {
            key: "owner_name",
            label: "Customer",
            // One person can own several fleets, so the owner's name alone names three identical buttons and tells
            // nobody which fleet they are opening. The name read aloud carries the fleet as well; the name on
            // screen stays the person, which is what the office looks for.
            cell: (row) => (
              <button
                type="button"
                className="text-button"
                aria-label={`${row.owner_name ?? "Owner not set"}, ${row.name}`}
                onClick={() => setSelected(row)}
              >
                {row.owner_name ?? "Owner not set"}
              </button>
            ),
          },
          { key: "name", label: "Fleet", cell: (row) => row.name },
          { key: "kind", label: "Business type", cell: (row) => fleetKindLabel(row.kind) },
          { key: "status", label: "Status", cell: (row) => <StatusPill status={row.status} /> },
          { key: "created", label: "Joined", cell: (row) => formatDate(row.created_at) },
        ]}
      />
      {selected ? (
        <CustomerDetails
          customer={selected}
          services={services}
          canEdit={canEdit}
          canSetNoise={can(actor, "platform_settings")}
          onClose={closed}
        />
      ) : null}
      {onboarding ? <OnboardCustomer services={services} onClose={closed} /> : null}
    </>
  );
}

export function Packages({ services }: { services: OfficeServices }) {
  const resource = useResource(
    useCallback(
      (signal: AbortSignal) =>
        services.packages.list(
          {
            limit: 100,
          },
          signal,
        ),
      [services],
    ),
  );

  return (
    <>
      <PageTitle
        eyebrow="PACKAGES"
        title="Simple packages. Clear terms."
        description="Current prices and scheduled terms for your service packages."
      />
      {resource.error ? (
        <ErrorNotice error={resource.error} retry={resource.reload} />
      ) : (
        <div className="package-grid">
          {resource.data?.items.map((item) => (
            <Panel className="package-card" key={item.code}>
              <StatusPill status={item.active ? "active" : "inactive"} />
              <h2>{item.name}</h2>
              <div className="package-price">{formatMoney(item.price_cents)}</div>
              <small>per vehicle · {item.period_days ?? "—"} day period</small>
              <ul>
                {item.features.map((feature) => (
                  <li key={feature}>{feature.replaceAll("_", " ")}</li>
                ))}
              </ul>
              {item.next_from ? (
                <p>
                  Scheduled price: {formatMoney(item.next_price_cents)} from{" "}
                  {formatDate(item.next_from)}
                </p>
              ) : null}
            </Panel>
          ))}
        </div>
      )}
    </>
  );
}

export function Devices({ services, actor }: { services: OfficeServices; actor: Me }) {
  const canEdit = can(actor, "inventory_edit");
  const [selected, setSelected] = useState<TrackerOut | null>(null);
  const [adding, setAdding] = useState(false);
  const [revision, setRevision] = useState(0);
  const changed = useCallback(() => setRevision((value) => value + 1), []);
  const [status, setStatus] = useState("");
  const [rejected, setRejected] = useState(false);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) =>
      services.devices.list({ ...params, ...(status ? { status } : {}) }, signal),
    [services, status],
  );
  const refused = useResource(
    useCallback((signal: AbortSignal) => services.devices.rejected(signal), [services]),
  );

  return (
    <>
      <PageTitle
        eyebrow="TRACKERS & INVENTORY"
        title="Every device, in view."
        description="Connection health, SIM attestation, commissioning and the command trail."
      >
        {canEdit ? <Button onClick={() => setAdding(true)}>Add tracker</Button> : null}
        <Button className="ghost" onClick={() => setRejected((value) => !value)}>
          {rejected ? "Show inventory" : "Rejected connections"}
        </Button>
      </PageTitle>
      {rejected ? (
        <Panel>
          <div className="panel-heading">
            <h2>Rejected connections</h2>
            <Button className="ghost" onClick={refused.reload}>
              Refresh
            </Button>
          </div>
          {refused.loading ? (
            <div className="loading-area">
              <Spinner />
            </div>
          ) : refused.error ? (
            <ErrorNotice error={refused.error} retry={refused.reload} />
          ) : (
            <DataTable
              rows={refused.data?.items ?? []}
              rowKey={(row) => row.imei}
              columns={[
                { key: "imei", label: "IMEI", cell: (row) => row.imei },
                { key: "attempts", label: "Attempts", cell: (row) => row.attempts },
                { key: "first", label: "First attempt", cell: (row) => formatDate(row.first_seen) },
                { key: "last", label: "Last attempt", cell: (row) => formatTime(row.last_seen) },
              ]}
            />
          )}
        </Panel>
      ) : (
        <Records
          key={status}
          title="Tracker inventory"
          paging="numbered"
          searchMaxLength={16}
          searchPlaceholder="IMEI or plate…"
          load={load}
          revision={revision}
          rowKey={(row) => row.imei}
          toolbar={
            <label>
              Inventory status
              <select value={status} onChange={(event) => setStatus(event.target.value)}>
                <option value="">All statuses</option>
                {["stock", "assigned", "online", "offline", "tamper", "retired"].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
          }
          columns={[
            {
              key: "imei",
              label: "IMEI",
              cell: (row) => (
                <button type="button" className="text-button" onClick={() => setSelected(row)}>
                  {row.imei}
                </button>
              ),
            },
            { key: "model", label: "Model", cell: (row) => row.model },
            { key: "plate", label: "Vehicle", cell: (row) => row.plate ?? "Not fitted" },
            {
              key: "status",
              label: "Inventory",
              cell: (row) => <StatusPill status={row.status} />,
            },
            {
              key: "online",
              label: "Connection",
              cell: (row) => (
                <StatusPill
                  status={row.quarantined ? "quarantined" : row.online ? "online" : "offline"}
                />
              ),
            },
            {
              key: "sim",
              label: "SIM check",
              cell: (row) =>
                row.sim_matches === null
                  ? "Not verified"
                  : row.sim_matches
                    ? "Matched"
                    : "Mismatch",
            },
            { key: "seen", label: "Last report", cell: (row) => formatTime(row.last_seen) },
          ]}
        />
      )}
      {adding ? (
        <StockAdd
          services={services}
          onClose={() => setAdding(false)}
          onAdded={(tracker) => {
            setAdding(false);
            changed();
            setRejected(false);
            setSelected(tracker);
          }}
        />
      ) : null}
      {selected ? (
        <TrackerDetails
          key={selected.imei}
          tracker={selected}
          services={services}
          canEdit={canEdit}
          onChanged={changed}
          onClose={() => setSelected(null)}
        />
      ) : null}
    </>
  );
}

export function Installations({ services }: { services: OfficeServices }) {
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.jobs.list(params, signal),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="INSTALLATION DESK"
        title="From request to live tracker."
        description="Follow assigned jobs through fitting, live checks and activation."
      />
      <Records
        title="Installation jobs"
        paging="numbered"
        searchMaxLength={16}
        searchPlaceholder="Plate or IMEI…"
        load={load}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "plate",
            label: "Vehicle",
            cell: (row) => <strong>{row.plate}</strong>,
          },
          {
            key: "when",
            label: "Scheduled",
            cell: (row) => `${formatDate(row.scheduled_for)} · ${formatTime(row.scheduled_for)}`,
          },
          {
            key: "device",
            label: "Tracker",
            cell: (row) => row.imei ?? "Not scanned yet",
          },
          {
            key: "status",
            label: "Progress",
            cell: (row) => <StatusPill status={row.status} />,
          },
          {
            key: "active",
            label: "Activated",
            cell: (row) => formatDate(row.activated_at),
          },
        ]}
      />
    </>
  );
}

export function Technicians({ services, actor }: { services: OfficeServices; actor: Me }) {
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.identity.technicians(params, signal),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="TECHNICIANS"
        title="The people in the field."
        description="Technician identities, their account status and the replacement phones waiting for your approval."
      />
      <PhoneApprovalsPanel services={services} canApprove={can(actor, "technicians_edit")} />
      <PhoneAutoApprovalsPanel services={services} canApprove={can(actor, "technicians_edit")} />
      <UserDirectory title="Technician accounts" load={load} />
    </>
  );
}

export function Staff({ services, actor }: { services: OfficeServices; actor: Me }) {
  const [adding, setAdding] = useState(false);
  const [revision, setRevision] = useState(0);
  const canManage = can(actor, "staff_manage");
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => {
      void revision;

      return services.identity.staff(params, signal);
    },
    [services, revision],
  );

  return (
    <>
      <PageTitle
        eyebrow="STAFF"
        title="Office access, clearly assigned."
        description="Review staff roles, account status and authentication setup."
      />
      {canManage ? (
        <div className="rada-page-actions">
          <Button onClick={() => setAdding(true)}>Add staff</Button>
        </div>
      ) : null}
      <UserDirectory
        title="Staff accounts"
        load={load}
        actions={(row, close) => (
          <StaffActions
            staff={row}
            services={services}
            actor={actor}
            onDone={() => {
              close();
              setRevision((value) => value + 1);
            }}
          />
        )}
      />
      {adding ? (
        <AddStaff
          services={services}
          onClose={() => setAdding(false)}
          onAdded={() => setRevision((value) => value + 1)}
        />
      ) : null}
    </>
  );
}

function UserDirectory({
  title,
  load,
  actions,
}: {
  title: string;
  actions?: (row: UserOut, close: () => void) => ReactNode;
  load: (
    params: ListParams,
    signal: AbortSignal,
  ) => ReturnType<OfficeServices["identity"]["staff"]>;
}) {
  const [selected, setSelected] = useState<UserOut | null>(null);

  return (
    <>
      <Records
        title={title}
        paging="numbered"
        load={load}
        rowKey={(row) => row.id}
        searchMaxLength={120}
        columns={[
          {
            key: "name",
            label: "Person",
            cell: (row) => (
              <button type="button" className="text-button" onClick={() => setSelected(row)}>
                {row.name ?? "Unnamed account"}
              </button>
            ),
          },
          {
            key: "role",
            label: "Role",
            cell: (row) => <StatusPill status={row.role ?? row.kind} />,
          },
          {
            key: "contact",
            label: "Contact",
            cell: (row) => row.email ?? row.phone ?? "Not available",
          },
          { key: "status", label: "Status", cell: (row) => <StatusPill status={row.status} /> },
        ]}
      />
      {selected ? (
        <Modal title={selected.name ?? "Account details"} onClose={() => setSelected(null)}>
          <DetailList
            items={[
              { label: "Account type", value: accountKindLabel(selected.kind) },
              {
                label: "Role",
                value: selected.role ? <StatusPill status={selected.role} /> : null,
              },
              { label: "Phone", value: selected.phone },
              { label: "Email", value: selected.email },
              { label: "Password", value: selected.has_password ? "Configured" : "Not configured" },
              { label: "Security cooling ends", value: formatDate(selected.cooling_until) },
              { label: "Created", value: formatDate(selected.created_at) },
            ]}
          />
          {actions ? actions(selected, () => setSelected(null)) : null}
        </Modal>
      ) : null}
    </>
  );
}

export function Audit({ services }: { services: OfficeServices }) {
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.audit.list(params, signal),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="ACTIVITY & AUDIT"
        title="A record you can follow."
        description="Review who changed what and when."
      />
      <Records
        title="Audit log"
        paging="keyset"
        load={load}
        rowKey={(row) => String(row.id)}
        searchMaxLength={64}
        searchPlaceholder="Action, like device."
        columns={[
          {
            key: "at",
            label: "When",
            cell: (row) => `${formatDate(row.at)} · ${formatTime(row.at)}`,
          },
          { key: "actor", label: "Who", cell: (row) => auditActorLabel(row.actor) },
          { key: "action", label: "Action", cell: (row) => auditActionLabel(row.what) },
          { key: "tenant", label: "Fleet", cell: (row) => auditTenantLabel(row.tenant) },
          { key: "details", label: "Details", cell: (row) => auditDetails(row.meta) },
        ]}
      />
    </>
  );
}
