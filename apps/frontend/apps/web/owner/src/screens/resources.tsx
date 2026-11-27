"use client";

import { can } from "@rada/access";
import { ApiError } from "@rada/api-client";
import {
  isOperationAvailable,
  type ListParams,
  type Me,
  type TripOut,
  type VehicleOut,
} from "@rada/contracts";
import {
  formatDate,
  formatDistance,
  formatMoney,
  formatTime,
  operatingDay,
  paymentTargetLabel,
  tripStatus,
} from "@rada/format";
import { journeyLine, partialReasons, type TripDetailOut, tripEnd, usualTripAt } from "@rada/trips";
import {
  Button,
  type CheckpointState,
  checkpointState,
  Notice,
  PageTitle,
  Panel,
  Spinner,
  StatusPill,
} from "@rada/ui-web";
import { DataTable, ErrorNotice, LiveMap, Modal, Records, useResource } from "@rada/ui-web/client";
import { useCallback, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { NoiseRuns } from "./noise";
import { InviteMember, MemberActions, RevokeInvite } from "./team-actions";
import { AddVehicle, EditVehicle, TrackerLink, VehicleStatusChange } from "./vehicle-actions";
import { VehicleMembersPanel } from "./vehicle-members";

export function FleetScreen({
  services,
  actor,
  demo = false,
}: {
  services: OwnerServices;
  actor: Me;
  demo?: boolean;
}) {
  const canEdit = can(actor, "vehicles_edit");
  const canAdd = canEdit && (demo || isOperationAvailable("vehicleCreate"));
  const canTrack = canEdit && (demo || isOperationAvailable("vehicleTrackerLink"));
  const canRename = canEdit && (demo || isOperationAvailable("vehicleUpdate"));
  const canMark = canEdit && (demo || isOperationAvailable("vehicleStatus"));
  const [selected, setSelected] = useState<VehicleOut | null>(null);
  const [adding, setAdding] = useState(false);
  const [listed, setListed] = useState(0);
  const changed = (vehicle: VehicleOut) => {
    setSelected(vehicle);
    setListed((value) => value + 1);
  };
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
      >
        {canAdd ? <Button onClick={() => setAdding(true)}>Add vehicle</Button> : null}
      </PageTitle>
      <Records
        key={listed}
        title="Vehicles"
        paging="numbered"
        searchMaxLength={16}
        searchPlaceholder="Part of a plate"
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
            cell: (row) => paymentTargetLabel(row.payment_target_kind, row.payment_target_ref),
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
                  : selected.current_imei
                    ? "Not available"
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
                {paymentTargetLabel(selected.payment_target_kind, selected.payment_target_ref)}
              </dd>
            </div>
          </dl>
          {canRename ? (
            <EditVehicle
              key={selected.id}
              services={services}
              vehicle={selected}
              onChanged={changed}
            />
          ) : null}
          {canTrack ? (
            <TrackerLink
              key={selected.id}
              services={services}
              vehicle={selected}
              onChanged={changed}
            />
          ) : null}
          {canMark ? (
            <VehicleStatusChange
              key={selected.id}
              services={services}
              vehicle={selected}
              onChanged={changed}
            />
          ) : null}
          <div className="form-actions">
            <Button onClick={() => setSelected(null)}>Done</Button>
          </div>
        </Modal>
      ) : null}
      {adding ? (
        <AddVehicle
          services={services}
          onClose={() => setAdding(false)}
          onAdded={(vehicle) => {
            setAdding(false);
            changed(vehicle);
          }}
        />
      ) : null}
    </>
  );
}

function formatDuration(seconds: number | null): string {
  return seconds === null ? "Not available" : `${Math.round(seconds / 60)} min`;
}

export function TripsScreen({
  services,
  actor,
  demo = false,
}: {
  services: OwnerServices;
  actor: Me;
  demo?: boolean;
}) {
  const [today] = useState(() => operatingDay(new Date()));
  const [day, setDay] = useState(today);
  const [selected, setSelected] = useState<TripOut | null>(null);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.trips.list(day, params, signal),
    [services, day],
  );

  return (
    <>
      <PageTitle
        eyebrow="TRIPS"
        title="Every trip accounted for."
        description="Trips and collections are matched by your fleet service, one operating day at a time."
      />
      <Records
        key={day}
        title="Trips"
        paging="keyset"
        search={false}
        load={load}
        rowKey={(row) => row.id}
        toolbar={
          <label>
            Operating day
            <input
              type="date"
              value={day}
              max={today}
              required
              onChange={(event) => {
                if (event.target.value) {
                  setDay(event.target.value);
                }
              }}
            />
          </label>
        }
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
            key: "route",
            label: "Journey",
            cell: (row) => (
              <>
                {row.start_zone ?? "Unknown start"} → {tripEnd(row)}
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
            cell: (row) => <TripStatus status={row.status} />,
          },
        ]}
      />
      <NoiseRuns services={services} actor={actor} day={day} />
      {selected ? (
        <TripDetails
          trip={selected}
          services={services}
          demo={demo}
          onClose={() => setSelected(null)}
        />
      ) : null}
    </>
  );
}

function TripDetails({
  trip,
  services,
  demo,
  onClose,
}: {
  trip: TripOut;
  services: OwnerServices;
  demo: boolean;
  onClose: () => void;
}) {
  const latest = useResource(
    useCallback((signal: AbortSignal) => services.trips.get(trip.id, signal), [services, trip.id]),
  );
  const gone = latest.error instanceof ApiError && latest.error.status === 404;
  const shown = latest.data ?? trip;

  return (
    <Modal title={`Trip · ${shown.plate}`} onClose={onClose}>
      {latest.error ? (
        <ErrorNotice error={latest.error} retry={gone ? undefined : latest.reload} />
      ) : null}
      {latest.loading ? <Spinner label="Fetching the latest trip details" /> : null}
      {gone ? null : (
        <TripFacts
          trip={shown}
          why={latest.data?.status === "short" ? partialReasons(latest.data) : []}
        />
      )}
      {latest.data?.route_key && (demo || isOperationAvailable("routeNorms")) ? (
        <UsualTrip
          routeKey={latest.data.route_key}
          departed={latest.data.started_at}
          services={services}
        />
      ) : null}
      {latest.data && latest.data.status !== "live" ? (
        <TripCheckpoints trip={latest.data} services={services} demo={demo} />
      ) : null}
      <div className="form-actions">
        <Button onClick={onClose}>Done</Button>
      </div>
    </Modal>
  );
}

function TripStatus({ status }: { status: string }) {
  const { label, tone } = tripStatus(status);

  return <StatusPill status={label} tone={tone} />;
}

function TripFacts({ trip, why }: { trip: TripOut; why: readonly string[] }) {
  return (
    <dl className="detail-list">
      <div>
        <dt>Status</dt>
        <dd>
          <TripStatus status={trip.status} />
        </dd>
      </div>
      {why.length > 0 ? (
        <div>
          <dt>Why partial</dt>
          <dd>
            {why.map((reason) => (
              <p key={reason}>{reason}</p>
            ))}
          </dd>
        </div>
      ) : null}
      <div>
        <dt>Journey</dt>
        <dd>{journeyLine(trip.start_zone, trip.via, tripEnd(trip))}</dd>
      </div>
      <div>
        <dt>Departed</dt>
        <dd>
          {formatDate(trip.started_at)} · {formatTime(trip.started_at)}
        </dd>
      </div>
      <div>
        <dt>Arrived</dt>
        <dd>{trip.ended_at ? formatTime(trip.ended_at) : "Still on the road"}</dd>
      </div>
      <div>
        <dt>Duration</dt>
        <dd>{formatDuration(trip.duration_s)}</dd>
      </div>
      <div>
        <dt>Distance</dt>
        <dd>{formatDistance(trip.distance_m)}</dd>
      </div>
      <div>
        <dt>Stops</dt>
        <dd>{trip.stops ?? "Not available"}</dd>
      </div>
      <div>
        <dt>Top speed</dt>
        <dd>{trip.max_speed === null ? "Not available" : `${trip.max_speed} km/h`}</dd>
      </div>
      <div>
        <dt>Expected takings</dt>
        <dd>{formatMoney(trip.expected_cents)}</dd>
      </div>
      <div>
        <dt>M-Pesa matched</dt>
        <dd>{formatMoney(trip.taken_cents)}</dd>
      </div>
      {trip.stale_close ? (
        <div>
          <dt>Closed</dt>
          <dd>The tracker stopped reporting, so this trip was closed without an arrival</dd>
        </div>
      ) : null}
    </dl>
  );
}

/**
 * The usual trip on this route at the time of day the trip departed, for comparison only, then the other times of day.
 * Shows nothing until a band has enough trips, or when the read fails.
 */
function UsualTrip({
  routeKey,
  departed,
  services,
}: {
  routeKey: string;
  departed: string;
  services: OwnerServices;
}) {
  const norms = useResource(
    useCallback(
      (signal: AbortSignal) => services.trips.routeNorms(routeKey, signal),
      [services, routeKey],
    ),
  );
  const items = norms.data?.items ?? [];
  if (items.length === 0) {
    return null;
  }
  const { current, others } = usualTripAt(items, departed);

  return (
    <dl className="detail-list" aria-label="Usual trip on this route">
      <div>
        <dt>Usual trip{current ? `, ${current.band}` : ""}</dt>
        <dd>
          {current
            ? `${current.usual} · ${current.basis}`
            : "Not enough trips at this time of day yet"}
        </dd>
      </div>
      {others.map((line) => (
        <div key={line.band}>
          <dt>Other times of day, {line.band}</dt>
          <dd>
            {line.usual} · {line.basis}
          </dd>
        </div>
      ))}
    </dl>
  );
}

const CHECKPOINT_WORDS: Record<CheckpointState, string> = {
  counted: "passed",
  unordered: "passed out of order",
  missed: "missed",
};

/** The learned route a closed trip was judged against, as the trip keeps it: a map of the checkpoints and their termini, and the same checkpoints as text. */
function TripCheckpoints({
  trip,
  services,
  demo,
}: {
  trip: TripDetailOut;
  services: OwnerServices;
  demo: boolean;
}) {
  const { checkpoints } = trip;
  const judged = checkpoints.length > 0;
  const mapAvailable = judged && (demo || isOperationAvailable("liveMap"));
  const zonesAvailable = judged && (demo || isOperationAvailable("zones"));
  const mapStyle = useResource(
    useCallback(
      (signal: AbortSignal) =>
        mapAvailable ? services.positions.mapStyle(signal) : Promise.resolve(null),
      [services, mapAvailable],
    ),
  );
  const zones = useResource(
    useCallback(
      (signal: AbortSignal) =>
        zonesAvailable ? services.positions.zones(signal) : Promise.resolve(null),
      [services, zonesAvailable],
    ),
  );
  const termini = useMemo(
    () =>
      (zones.data?.items ?? []).filter(
        (zone) => zone.name === trip.start_zone || zone.name === trip.end_zone,
      ),
    [zones.data, trip.start_zone, trip.end_zone],
  );
  if (!judged) {
    return <p>Not judged against a learned route</p>;
  }

  return (
    <section className="stack" aria-label="Route checkpoints">
      <h4>
        Checkpoints · {trip.checkpoints_passed} of {trip.checkpoints_total} passed in order
      </h4>
      {mapStyle.data ? (
        <LiveMap
          styleUrl={mapStyle.data.style_url}
          label="Map of this trip's route checkpoints"
          zones={termini}
          checkpoints={checkpoints}
          fallback={<Notice>The map could not be shown. The checkpoints are listed below.</Notice>}
        />
      ) : mapStyle.loading ? (
        <div className="live-map" aria-busy="true" />
      ) : null}
      <ol className="checkpoint-list">
        {checkpoints.map((checkpoint) => (
          <li key={checkpoint.idx}>
            {checkpoint.idx} of {trip.checkpoints_total} ·{" "}
            {CHECKPOINT_WORDS[checkpointState(checkpoint)]}
            {checkpoint.passed_at ? ` ${formatTime(checkpoint.passed_at)}` : ""}
          </li>
        ))}
      </ol>
    </section>
  );
}

export function TeamScreen({
  services,
  demo = false,
}: {
  services: OwnerServices;
  demo?: boolean;
}) {
  const [inviting, setInviting] = useState(false);
  const [revision, setRevision] = useState(0);
  const invites = useResource(
    useCallback((signal: AbortSignal) => services.members.invites(signal), [services]),
  );
  const changed = () => {
    setRevision((value) => value + 1);
    invites.reload();
  };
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
      >
        <Button onClick={() => setInviting(true)}>Invite member</Button>
      </PageTitle>
      {inviting ? (
        <InviteMember
          services={services}
          onDone={() => {
            setInviting(false);
            changed();
          }}
          onClose={() => setInviting(false)}
        />
      ) : null}
      <Records
        title="People on this account"
        paging="window"
        revision={revision}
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
                : row.vehicle_scope.length
                  ? `${row.vehicle_scope.length} selected vehicles`
                  : "No vehicles",
          },
          {
            key: "since",
            label: "Member since",
            cell: (row) => formatDate(row.since),
          },
          {
            key: "actions",
            label: "",
            cell: (row) => <MemberActions services={services} member={row} onDone={changed} />,
          },
        ]}
      />
      {demo || isOperationAvailable("vehicleMembersSet") ? (
        <VehicleMembersPanel services={services} revision={revision} onSaved={changed} />
      ) : null}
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
              { key: "role", label: "Role", cell: (row) => <StatusPill status={row.role} /> },
              {
                key: "scope",
                label: "Vehicle access",
                cell: (row) =>
                  row.vehicle_scope === null
                    ? "All permitted vehicles"
                    : row.vehicle_scope.join(", ") || "No vehicles",
              },
              { key: "expires", label: "Expires", cell: (row) => formatDate(row.expires_at) },
              {
                key: "actions",
                label: "",
                cell: (row) => <RevokeInvite services={services} invite={row} onDone={changed} />,
              },
            ]}
          />
        )}
      </Panel>
    </>
  );
}
