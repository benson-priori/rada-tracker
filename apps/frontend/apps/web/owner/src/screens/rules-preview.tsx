"use client";

import type {
  Me,
  RulesPreviewDayOut,
  RulesPreviewOut,
  RulesPreviewSideOut,
  RulesPreviewTripOut,
} from "@rada/contracts";
import { formatDate, formatDistance, formatTime, tripStatus } from "@rada/format";
import { proposalChange, shownZonesNote } from "@rada/trips";
import { Panel, Spinner } from "@rada/ui-web";
import { DataTable, ErrorNotice, Modal, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OwnerServices } from "../services";

const CLOSE_REASONS: Readonly<Record<string, string>> = {
  arrived: "Arrived",
  returned_to_origin: "Came back to where it started",
  off_route_end: "Ended where none of its routes ends",
  timeout: "Reached no terminus in time",
  gap: "Tracker stopped reporting during the trip",
  stale: "Closed after the tracker went quiet",
  short_turn: "Turned short of a terminus",
  turned_back: "Turned back",
  long_stop: "Stopped for a long time",
};

const NO_DAYS = {
  title: "No trips to compare",
  detail: "No side has trips in this window.",
};

const NO_TRIPS = { title: "No trips", detail: "No trips on this side for this day." };

const closeReason = (code: string | null) =>
  code === null ? "" : (CLOSE_REASONS[code] ?? code.replaceAll("_", " "));

const km = (value: number) => formatDistance(value * 1000);

const sideLine = (side: RulesPreviewSideOut) =>
  `${side.trips} trips, ${side.done} done, ${km(side.km)}`;

function shownLine(day: RulesPreviewDayOut, previewZoneSet: number): string {
  const note = shownZonesNote(day.built_zone_sets, previewZoneSet);

  return note ? `${sideLine(day.built)} (${note})` : sideLine(day.built);
}

/** Read only: what the rules in force and the proposed rules build on the same zones, beside what the fleet was shown.
 * Nothing here changes a trip. */
export default function RulesPreviewScreen({ services }: { services: OwnerServices; actor: Me }) {
  const read = useResource(
    useCallback((signal: AbortSignal) => services.trips.rulesPreview(signal), [services]),
  );
  const [picked, setPicked] = useState<RulesPreviewDayOut | null>(null);
  const preview = read.data?.preview ?? null;

  return (
    <>
      <Panel aria-label="Rules preview">
        <div className="panel-section">
          <div className="section-heading">
            <div>
              <h3>Rules preview</h3>
              <p>
                The trips your fleet was shown, then the trips the rules in force and the proposed
                rules build from the same tracker data on today's zones. Change compares those two,
                so it shows what the proposal alone would change. Trips shown on older zones name
                those zones. Nothing on this page changes a trip, a report or pay. The rules change
                only after you agree to switch.
              </p>
            </div>
          </div>
          {read.error ? <ErrorNotice error={read.error} retry={read.reload} /> : null}
          {read.loading && !read.data ? <Spinner label="Loading the rules preview" /> : null}
          {read.data && !preview ? (
            <p>No preview yet. The first one is built overnight from the last seven days.</p>
          ) : null}
          {preview ? <Rules preview={preview} /> : null}
        </div>
      </Panel>
      {preview && read.data ? (
        <Panel aria-label="Days compared">
          <div className="panel-section">
            <h3>Each vehicle's day</h3>
            <DataTable
              rows={read.data.days}
              rowKey={(day) => `${day.vehicle_id}:${day.day}`}
              empty={NO_DAYS}
              columns={[
                {
                  key: "plate",
                  label: "Vehicle",
                  cell: (day) => (
                    <button type="button" className="text-button" onClick={() => setPicked(day)}>
                      {day.plate}
                    </button>
                  ),
                },
                { key: "day", label: "Day", cell: (day) => day.day },
                {
                  key: "built",
                  label: "As shown",
                  cell: (day) => shownLine(day, preview.zone_set_version),
                },
                { key: "current", label: "Current rules", cell: (day) => sideLine(day.current) },
                { key: "proposed", label: "Proposed", cell: (day) => sideLine(day.proposed) },
                { key: "change", label: "Change", cell: (day) => proposalChange(day) },
              ]}
            />
          </div>
        </Panel>
      ) : null}
      {picked && preview ? (
        <Modal wide title={`${picked.plate}, ${picked.day}`} onClose={() => setPicked(null)}>
          <DayTrips services={services} day={picked} zoneSet={preview.zone_set_version} />
        </Modal>
      ) : null}
    </>
  );
}

function Rules({ preview }: { preview: RulesPreviewOut }) {
  return (
    <dl className="facts">
      <dt>Days compared</dt>
      <dd>
        {preview.from_at.slice(0, 10)} to the day before {preview.until_at.slice(0, 10)}
      </dd>
      <dt>In force</dt>
      <dd>
        Engine {preview.live_engine}, thresholds v{preview.live_threshold_version}, zones v
        {preview.zone_set_version}
      </dd>
      <dt>Proposed</dt>
      <dd>
        Engine {preview.proposed_engine}, proposal v{preview.proposal_version}
        {preview.proposal_note ? `: ${preview.proposal_note}` : ""}
      </dd>
      <dt>Built</dt>
      <dd>
        {formatDate(preview.built_at)} {formatTime(preview.built_at)}
      </dd>
    </dl>
  );
}

function DayTrips({
  services,
  day,
  zoneSet,
}: {
  services: OwnerServices;
  day: RulesPreviewDayOut;
  zoneSet: number;
}) {
  const read = useResource(
    useCallback(
      (signal: AbortSignal) => services.trips.rulesPreviewDay(day.vehicle_id, day.day, signal),
      [services, day.vehicle_id, day.day],
    ),
  );

  if (read.error) {
    return <ErrorNotice error={read.error} retry={read.reload} />;
  }
  if (!read.data) {
    return <Spinner label="Loading this day's trips" />;
  }

  return (
    <>
      <h4>As shown ({shownLine(day, zoneSet)})</h4>
      <TripTable trips={read.data.built} />
      <h4>Current rules ({sideLine(day.current)})</h4>
      <TripTable trips={read.data.current} />
      <h4>Proposed ({sideLine(day.proposed)})</h4>
      <TripTable trips={read.data.proposed} />
    </>
  );
}

function TripTable({ trips }: { trips: readonly RulesPreviewTripOut[] }) {
  return (
    <DataTable
      rows={trips}
      rowKey={(trip) => trip.started_at}
      empty={NO_TRIPS}
      columns={[
        {
          key: "time",
          label: "Time",
          cell: (trip) =>
            `${formatTime(trip.started_at)} to ${trip.ended_at ? formatTime(trip.ended_at) : "open"}`,
        },
        { key: "from", label: "From", cell: (trip) => trip.start_zone ?? "Outside named zones" },
        { key: "to", label: "To", cell: (trip) => trip.end_zone ?? "Outside named zones" },
        { key: "status", label: "Status", cell: (trip) => tripStatus(trip.status).label },
        { key: "why", label: "How it closed", cell: (trip) => closeReason(trip.close_reason) },
        { key: "distance", label: "Distance", cell: (trip) => formatDistance(trip.distance_m) },
      ]}
    />
  );
}
