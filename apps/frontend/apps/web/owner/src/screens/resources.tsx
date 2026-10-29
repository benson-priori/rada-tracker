"use client";

import type { ListParams, VehicleOut } from "@rada/contracts";
import { formatDate, formatDistance, formatMoney, formatTime } from "@rada/format";
import { Button, PageTitle, Panel, Spinner, StatusPill } from "@rada/ui-web";
import { DataTable, ErrorNotice, Modal, Records, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OwnerServices } from "../services";

export function FleetScreen({ services }: { services: OwnerServices }) {
  const [selected, setSelected] = useState<VehicleOut | null>(null);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.fleet.list(params, signal),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="FLEET"
        title="Your vehicles."
        description="Review the vehicles you have access to, their trackers and payment details."
      />
      <Records
        title="Vehicles"
        searchMaxLength={16}
        load={load}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "plate",
            label: "Vehicle",
            cell: (row) => (
              <button type="button" className="text-button" onClick={() => setSelected(row)}>
                {row.plate}
              </button>
            ),
          },
          {
            key: "model",
            label: "Model",
            cell: (row) => row.model ?? "Not set",
          },
          {
            key: "status",
            label: "Status",
            cell: (row) => <StatusPill status={row.status} />,
          },
          {
            key: "tracker",
            label: "Tracker",
            cell: (row) => row.current_imei ?? "Awaiting installation",
          },
          {
            key: "target",
            label: "Payment target",
            cell: (row) => row.payment_target_ref ?? "Not set",
          },
        ]}
      />
      {selected ? (
        <Modal title={selected.plate} onClose={() => setSelected(null)}>
          <dl className="detail-list">
            <div>
              <dt>Status</dt>
              <dd>
                <StatusPill status={selected.status} />
              </dd>
            </div>
            <div>
              <dt>Added to fleet</dt>
              <dd>{formatDate(selected.created_at)}</dd>
            </div>
            <div>
              <dt>Tracker linked</dt>
              <dd>
                {selected.device_since
                  ? `${formatDate(selected.device_since)} · ${formatTime(selected.device_since)}`
                  : "No tracker linked"}
              </dd>
            </div>
            <div>
              <dt>Vehicle model</dt>
              <dd>{selected.model ?? "Not set"}</dd>
            </div>
            <div>
              <dt>Seats</dt>
              <dd>{selected.seats ?? "Not set"}</dd>
            </div>
            <div>
              <dt>Tracker IMEI</dt>
              <dd>{selected.current_imei ?? "Awaiting installation"}</dd>
            </div>
            <div>
              <dt>Payment target</dt>
              <dd>
                {selected.payment_target_kind} {selected.payment_target_ref ?? "Not set"}
              </dd>
            </div>
          </dl>
          <div className="form-actions">
            <Button onClick={() => setSelected(null)}>Done</Button>
          </div>
        </Modal>
      ) : null}
    </>
  );
}

export function TripsScreen({ services }: { services: OwnerServices }) {
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.trips.list(params, signal),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="TRIPS"
        title="Every trip accounted for."
        description="Trips and collections are matched by your fleet service."
      />
      <Records
        title="Trips"
        load={load}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "plate",
            label: "Vehicle",
            cell: (row) => <strong>{row.plate}</strong>,
          },
          {
            key: "route",
            label: "Journey",
            cell: (row) => (
              <>
                {row.start_zone ?? "Unknown start"} → {row.end_zone ?? "In progress"}
              </>
            ),
          },
          {
            key: "time",
            label: "Departure",
            cell: (row) => formatTime(row.started_at),
          },
          {
            key: "distance",
            label: "Distance",
            cell: (row) => formatDistance(row.distance_m),
          },
          {
            key: "money",
            label: "M-Pesa",
            cell: (row) => formatMoney(row.taken_cents),
          },
          {
            key: "status",
            label: "Status",
            cell: (row) => <StatusPill status={row.status} />,
          },
        ]}
      />
    </>
  );
}

export function ZonesScreen({ services }: { services: OwnerServices }) {
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.positions.zones(params, signal),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="DESTINATIONS & AREAS"
        title="Places your fleet serves."
        description="Destinations and service areas used to recognise trips."
      />
      <Records
        title="Published zones"
        search={false}
        load={load}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "name",
            label: "Place",
            cell: (row) => <strong>{row.name}</strong>,
          },
          {
            key: "kind",
            label: "Use",
            cell: (row) => (row.main ? "Main destination" : "Service area"),
          },
          {
            key: "radius",
            label: "Radius",
            cell: (row) => `${row.radius_m} m`,
          },
          {
            key: "coordinates",
            label: "Coordinates",
            cell: (row) => `${row.lat.toFixed(5)}, ${row.lon.toFixed(5)}`,
          },
        ]}
      />
    </>
  );
}

export function TeamScreen({ services }: { services: OwnerServices }) {
  const invites = useResource(
    useCallback((signal: AbortSignal) => services.members.invites(signal), [services]),
  );
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.members.list(params, signal),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="PEOPLE"
        title="The people behind your fleet."
        description="See who can access your account and which vehicles they can view."
      />
      <Records
        title="People on this account"
        search={false}
        load={load}
        rowKey={(row) => row.user_id}
        columns={[
          {
            key: "name",
            label: "Person",
            cell: (row) => <strong>{row.name ?? "Account member"}</strong>,
          },
          {
            key: "phone",
            label: "Contact",
            cell: (row) => row.phone ?? "Not available",
          },
          {
            key: "role",
            label: "Role",
            cell: (row) => <StatusPill status={row.role} />,
          },
          {
            key: "scope",
            label: "Vehicle access",
            cell: (row) =>
              row.vehicle_scope === null
                ? "All permitted vehicles"
                : `${row.vehicle_scope.length} selected vehicles`,
          },
          {
            key: "since",
            label: "Member since",
            cell: (row) => formatDate(row.since),
          },
        ]}
      />
      <Panel>
        <div className="panel-heading">
          <div>
            <h2>Open invitations</h2>
            <span>Access is granted only when an invitation is accepted</span>
          </div>
        </div>
        {invites.loading ? (
          <Spinner label="Loading invitations" />
        ) : invites.error ? (
          <ErrorNotice error={invites.error} retry={invites.reload} />
        ) : (
          <DataTable
            rows={invites.data?.items ?? []}
            rowKey={(row) => row.id}
            columns={[
              { key: "phone", label: "Invited contact", cell: (row) => row.phone },
              { key: "role", label: "Role", cell: (row) => row.role },
              {
                key: "scope",
                label: "Vehicle access",
                cell: (row) =>
                  row.vehicle_scope === null
                    ? "All permitted vehicles"
                    : row.vehicle_scope.join(", ") || "No vehicles",
              },
              { key: "expires", label: "Expires", cell: (row) => formatDate(row.expires_at) },
            ]}
          />
        )}
      </Panel>
    </>
  );
}
