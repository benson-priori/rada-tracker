"use client";

import { type FleetVehiclePosition, isOperationAvailable, type Me } from "@rada/contracts";
import { formatDistance, formatMoney, formatTime } from "@rada/format";
import {
  Button,
  EmptyState,
  Metric,
  PageTitle,
  Panel,
  PositionMap,
  scopedPath,
  StatusPill,
} from "@rada/ui-web";
import { DataTable, ErrorNotice, useResource } from "@rada/ui-web/client";
import { useCallback } from "react";

import type { OwnerServices } from "../services";

export default function Dashboard({
  services,
  actor,
  demo = false,
}: {
  services: OwnerServices;
  actor: Me;
  demo?: boolean;
}) {
  const positionsAvailable = demo || isOperationAvailable("positions");
  const alertsAvailable = demo || isOperationAvailable("alerts");
  const days = useResource(
    useCallback(
      (signal: AbortSignal) =>
        services.reports.list(
          {
            days: 1,
          },
          signal,
        ),
      [services],
    ),
  );
  const positions = useResource(
    useCallback(
      (signal: AbortSignal) =>
        positionsAvailable
          ? services.positions.latest(signal)
          : Promise.resolve({ items: [], next_cursor: null }),
      [services, positionsAvailable],
    ),
  );
  const alerts = useResource(
    useCallback(
      (signal: AbortSignal) =>
        alertsAvailable
          ? services.alerts.list(
              {
                status: "open",
                limit: 5,
              },
              signal,
            )
          : Promise.resolve({ items: [], next_cursor: null }),
      [services, alertsAvailable],
    ),
  );
  const day = days.data?.items.at(-1);
  const refresh = () => {
    days.reload();
    positions.reload();
    alerts.reload();
  };

  return (
    <>
      <PageTitle
        eyebrow="YOUR FLEET, AT A GLANCE"
        title="Every journey in view."
        description={day ? `Operating day · ${day.day}` : "Current operating day"}
      >
        <Button className="ghost" onClick={refresh}>
          ↻ Refresh
        </Button>
        <a className="rada-button" href={scopedPath("/fleet", actor.tenant_id)}>
          View vehicles →
        </a>
      </PageTitle>
      {days.error ? <ErrorNotice error={days.error} retry={days.reload} /> : null}
      <div className="metric-grid">
        <Metric label="Vehicles" value={day?.vehicles ?? "—"} hint="In your permitted scope" />
        <Metric label="Trips completed" value={day?.trips ?? "—"} hint="Current operating day" />
        <Metric
          label="M-Pesa collected"
          value={day ? formatMoney(day.taken_cents) : "—"}
          hint="Matched by your fleet service"
        />
        <Metric
          label="Distance covered"
          value={day ? formatDistance(day.km_m) : "—"}
          hint={day?.km_source ? `Source: ${day.km_source}` : "Reported distance"}
        />
      </div>
      <div className="dashboard-grid">
        <Panel>
          <div className="panel-heading">
            <div>
              <h2>Current positions</h2>
              <span>See where your vehicles last reported</span>
            </div>
            <StatusPill
              status={
                positions.loading ? "loading" : positions.error ? "unavailable" : "Latest reports"
              }
            />
          </div>
          {!positionsAvailable ? (
            <EmptyState
              title="Location feed is not connected"
              detail="Vehicle details and operating-day reports are available from your fleet workspace."
            />
          ) : positions.error ? (
            <ErrorNotice error={positions.error} retry={positions.reload} />
          ) : positions.data?.items.length ? (
            <PositionMap positions={positions.data.items} />
          ) : (
            <EmptyState
              title={positions.loading ? "Loading positions…" : "No positions yet"}
              detail="Trackers will appear here after they report a position."
            />
          )}
        </Panel>
        <Panel>
          <div className="panel-heading">
            <div>
              <h2>Needs your attention</h2>
              <span>Open alerts for your fleet</span>
            </div>
            <a href={scopedPath("/alerts", actor.tenant_id)}>View all →</a>
          </div>
          {!alertsAvailable ? (
            <EmptyState
              title="Alerts are not available in this workspace"
              detail="Review your vehicles and reports while the alert service is connected."
            />
          ) : alerts.error ? (
            <ErrorNotice error={alerts.error} retry={alerts.reload} />
          ) : alerts.data?.items.length ? (
            alerts.data.items.slice(0, 3).map((alert) => (
              <article className="alert-row" key={alert.id}>
                <span className="alert-icon" aria-hidden="true">
                  !
                </span>
                <div>
                  <h3>{alert.title}</h3>
                  <p>{alert.body}</p>
                  <small>
                    {alert.plate ?? "Fleet"} · {formatTime(alert.raised_at)}
                  </small>
                </div>
              </article>
            ))
          ) : (
            <EmptyState
              title={alerts.loading ? "Loading alerts…" : "All clear"}
              detail="Open alerts will appear here when your fleet needs attention."
            />
          )}
        </Panel>
      </div>
      <Panel>
        <div className="panel-heading">
          <div>
            <h2>Your vehicles</h2>
            <span>Latest position reports · up to 100 vehicles</span>
          </div>
          <a href={scopedPath("/fleet", actor.tenant_id)}>Open fleet →</a>
        </div>
        {positions.data?.items.length ? (
          <DataTable
            rows={positions.data.items}
            rowKey={(row: FleetVehiclePosition) => row.vehicle_id}
            columns={[
              {
                key: "plate",
                label: "Vehicle",
                cell: (row) => <strong>{row.plate}</strong>,
              },
              {
                key: "place",
                label: "Last reported area",
                cell: (row) => row.zone_name ?? "Outside named zones",
              },
              {
                key: "state",
                label: "Status",
                cell: (row) => (
                  <StatusPill
                    status={
                      row.stale || !row.online ? "offline" : row.moving ? "Moving" : "Stopped"
                    }
                  />
                ),
              },
              {
                key: "speed",
                label: "Speed",
                cell: (row) =>
                  row.stale
                    ? "Not current"
                    : row.speed === null
                      ? "Not available"
                      : `${row.speed} km/h`,
              },
              {
                key: "time",
                label: "Last report",
                cell: (row) => formatTime(row.time),
              },
            ]}
          />
        ) : (
          <EmptyState title="Vehicle status" detail="Latest reports will appear when available." />
        )}
      </Panel>
    </>
  );
}
