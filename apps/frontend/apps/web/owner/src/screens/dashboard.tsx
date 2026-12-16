"use client";

import { isOperationAvailable, type LiveTripOut, type Me, type PositionOut } from "@rada/contracts";
import { formatDistance, formatMoney, formatTime } from "@rada/format";
import { transferIsOpen } from "@rada/tenancy";
import { journeyLine } from "@rada/trips";
import {
  Button,
  EmptyState,
  Metric,
  NextIcon,
  Notice,
  PageTitle,
  Panel,
  PositionMap,
  scopedPath,
  StatusPill,
} from "@rada/ui-web";
import {
  DataTable,
  DayBar,
  ErrorNotice,
  LiveMap,
  usePolling,
  useResource,
} from "@rada/ui-web/client";
import { RefreshCw, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useCallback } from "react";

import type { OwnerServices } from "../services";
import { useDays } from "./use-days";

const LIVE_POLL_MS = 15_000;

const tripRoute = (trip: LiveTripOut) => journeyLine(trip.start_zone, trip.via);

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
  const liveTripsAvailable = demo || isOperationAvailable("liveTrips");
  const mapAvailable = demo || isOperationAvailable("liveMap");
  const zonesAvailable = demo || isOperationAvailable("zones");
  const { day: chosen, span, bounds, choose, isToday } = useDays(services, "reports");
  const days = useResource(
    useCallback(
      (signal: AbortSignal) =>
        services.reports.list(isToday ? { days: 1 } : { days: 1, to: chosen }, signal),
      [services, isToday, chosen],
    ),
  );
  const positions = usePolling(
    useCallback(
      (signal: AbortSignal) =>
        positionsAvailable ? services.positions.latest(signal) : Promise.resolve({ items: [] }),
      [services, positionsAvailable],
    ),
    LIVE_POLL_MS,
  );
  const liveTrips = usePolling(
    useCallback(
      (signal: AbortSignal) =>
        liveTripsAvailable ? services.trips.live(signal) : Promise.resolve({ items: [] }),
      [services, liveTripsAvailable],
    ),
    LIVE_POLL_MS,
  );
  const mapStyle = useResource(
    useCallback(
      (signal: AbortSignal) =>
        mapAvailable && positionsAvailable
          ? services.positions.mapStyle(signal)
          : Promise.resolve(null),
      [services, mapAvailable, positionsAvailable],
    ),
  );
  const zones = useResource(
    useCallback(
      (signal: AbortSignal) =>
        zonesAvailable ? services.positions.zones(signal) : Promise.resolve(null),
      [services, zonesAvailable],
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
  const incoming = useResource(
    useCallback(
      (signal: AbortSignal) =>
        demo ? Promise.resolve({ items: [] }) : services.transfers.myList(signal),
      [services, demo],
    ),
  );
  const handedToYou = (incoming.data?.items ?? []).some(transferIsOpen);
  const day = days.data?.items.at(-1);
  const refresh = () => {
    days.reload();
    positions.reload();
    liveTrips.reload();
    zones.reload();
    alerts.reload();
  };

  return (
    <>
      {handedToYou ? (
        <Notice>
          A fleet is being handed to you. <Link href="/ownership-transfers">Review it</Link>
        </Notice>
      ) : null}
      <PageTitle
        eyebrow="YOUR FLEET, AT A GLANCE"
        title="Every journey in view."
        description={
          isToday && !day ? "Current operating day" : `Operating day · ${day?.day ?? chosen}`
        }
      >
        <DayBar span={span} bounds={bounds} onChange={choose} />
        <Button className="ghost" onClick={refresh}>
          <RefreshCw size={16} aria-hidden="true" /> Refresh
        </Button>
        <Link className="rada-button" href={scopedPath("/fleet", actor.tenant_id)}>
          View vehicles <NextIcon />
        </Link>
      </PageTitle>
      {days.error ? <ErrorNotice error={days.error} retry={days.reload} /> : null}
      <div className="metric-grid">
        <Metric label="Vehicles" value={day?.vehicles ?? "—"} hint="In your permitted scope" />
        <Metric
          label="Trips completed"
          value={day?.trips ?? "—"}
          hint={isToday ? "Current operating day" : `Operating day ${chosen}`}
        />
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
              <span>See where your vehicles are and which zone they are in</span>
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
          ) : positions.error && !positions.data ? (
            <ErrorNotice error={positions.error} retry={positions.reload} />
          ) : positions.data?.items.length ? (
            mapStyle.data ? (
              <LiveMap
                label="Live map of your vehicles and zones"
                positions={positions.data.items}
                zones={zones.data?.items}
                fallback={<PositionMap positions={positions.data.items} />}
              />
            ) : mapStyle.loading ? (
              <div className="live-map" aria-busy="true" />
            ) : (
              <PositionMap positions={positions.data.items} />
            )
          ) : (
            <EmptyState
              title={positions.loading ? "Loading positions…" : "No positions yet"}
              detail="Trackers will appear here after they report a position."
            />
          )}
        </Panel>
        <div className="stack">
          {liveTripsAvailable ? (
            <Panel>
              <div className="panel-heading">
                <div>
                  <h2>On the road now</h2>
                  <span>Trips under way, from their start zone</span>
                </div>
                <Link href={scopedPath("/trips", actor.tenant_id)}>
                  All trips <NextIcon />
                </Link>
              </div>
              {liveTrips.error && !liveTrips.data ? (
                <ErrorNotice error={liveTrips.error} retry={liveTrips.reload} />
              ) : liveTrips.data?.items.length ? (
                liveTrips.data.items.map((trip) => (
                  <article className="live-trip-row" key={trip.id}>
                    <h3>{trip.plate}</h3>
                    <p>{tripRoute(trip)}</p>
                    <small>
                      Departed {formatTime(trip.started_at)} · {formatDistance(trip.distance_m)}
                    </small>
                  </article>
                ))
              ) : (
                <EmptyState
                  title={liveTrips.loading ? "Loading trips…" : "No trips in progress"}
                  detail="A trip appears here once a vehicle leaves its starting area."
                />
              )}
            </Panel>
          ) : null}
          <Panel>
            <div className="panel-heading">
              <div>
                <h2>Needs your attention</h2>
                <span>Open alerts for your fleet</span>
              </div>
              <Link href={scopedPath("/alerts", actor.tenant_id)}>
                View all <NextIcon />
              </Link>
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
                    <TriangleAlert size={16} />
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
      </div>
      <Panel>
        <div className="panel-heading">
          <div>
            <h2>Your vehicles</h2>
            <span>Latest position reports · up to 100 vehicles</span>
          </div>
          <Link href={scopedPath("/fleet", actor.tenant_id)}>
            Open fleet <NextIcon />
          </Link>
        </div>
        {positions.data?.items.length ? (
          <DataTable
            rows={positions.data.items}
            rowKey={(row: PositionOut) => row.vehicle_id}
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
