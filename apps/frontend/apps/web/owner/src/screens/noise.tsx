"use client";

import { can } from "@rada/access";
import type { ListParams, Me, VehicleOut } from "@rada/contracts";
import { formatDistance, formatTime } from "@rada/format";
import {
  type KindShownOut,
  type NoiseChoice,
  noiseChoice,
  type NoiseKind,
  noiseKindLabel,
  noiseRunLine,
  type NoiseRunOut,
  noiseShown,
  shownWord,
  type VisibilityOut,
} from "@rada/trips";
import { Panel, Spinner, StatusPill } from "@rada/ui-web";
import {
  DataTable,
  ErrorNotice,
  Modal,
  Records,
  useMutation,
  useResource,
} from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OwnerServices } from "../services";

const CHOICES: readonly { value: NoiseChoice; label: string }[] = [
  { value: "follow", label: "Follow the office" },
  { value: "show", label: "Show" },
  { value: "hide", label: "Hide" },
];

const NO_RUNS = {
  title: "Nothing to list",
  detail: "This vehicle has no shown movements on this operating day.",
};

interface Change {
  kind: NoiseKind;
  shown: boolean | null;
}

const inForce = (item: KindShownOut) =>
  item.owner === null ? `${shownWord(item.shown)}, as the office set` : shownWord(item.shown);

/** Display only: what a fleet chooses here never changes what counts as a trip, in pay or in a report. */
export function NoiseRuns({
  services,
  actor,
  day,
}: {
  services: OwnerServices;
  actor: Me;
  day: string;
}) {
  const read = useResource(
    useCallback((signal: AbortSignal) => services.noise.visibility(signal), [services]),
  );
  const [saved, setSaved] = useState<VisibilityOut | null>(null);
  const items = (saved ?? read.data)?.items;

  return (
    <>
      <Panel aria-label="Other movements">
        <div className="panel-section">
          <div className="section-heading">
            <div>
              <h3>Other movements</h3>
              <p>
                Stage loops, yard moves and garage, car wash and fuel visits are never trips. They
                are not in trip counts, pay or report totals. You only choose whether to see them
                here.
              </p>
            </div>
          </div>
          {read.error ? <ErrorNotice error={read.error} retry={read.reload} /> : null}
          {read.loading && !items ? <Spinner label="Loading what your fleet shows" /> : null}
          {items ? (
            <KindChoices
              items={items}
              services={services}
              canEdit={can(actor, "zones_edit")}
              onSaved={setSaved}
            />
          ) : null}
        </div>
      </Panel>
      {items?.some((item) => item.shown) ? <VehicleRuns services={services} day={day} /> : null}
    </>
  );
}

function KindChoices({
  items,
  services,
  canEdit,
  onSaved,
}: {
  items: readonly KindShownOut[];
  services: OwnerServices;
  canEdit: boolean;
  onSaved: (visibility: VisibilityOut) => void;
}) {
  const mutation = useMutation(
    useCallback(
      (change: Change) => services.noise.setVisibility(change.kind, change.shown),
      [services],
    ),
  );
  const save = async (change: Change) => {
    const result = await mutation.run(change);
    if (result.ok) {
      onSaved(result.value);
    }
  };

  return (
    <>
      <DataTable
        rows={items}
        rowKey={(item) => item.kind}
        columns={[
          { key: "kind", label: "Movement", cell: (item) => noiseKindLabel(item.kind) },
          { key: "shown", label: "Now", cell: (item) => inForce(item) },
          ...(canEdit
            ? [
                {
                  key: "choice",
                  label: "Your choice",
                  cell: (item: KindShownOut) => (
                    <select
                      aria-label={`Your choice for ${noiseKindLabel(item.kind)}`}
                      value={noiseChoice(item.owner)}
                      disabled={mutation.pending}
                      onChange={(event) =>
                        void save({
                          kind: item.kind,
                          shown: noiseShown(event.target.value as NoiseChoice),
                        })
                      }
                    >
                      {CHOICES.map((choice) => (
                        <option key={choice.value} value={choice.value}>
                          {choice.label}
                        </option>
                      ))}
                    </select>
                  ),
                },
              ]
            : []),
        ]}
      />
      {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
    </>
  );
}

function VehicleRuns({ services, day }: { services: OwnerServices; day: string }) {
  const [picked, setPicked] = useState<VehicleOut | null>(null);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.fleet.list(params, signal),
    [services],
  );

  return (
    <>
      <Records
        title="Movements by vehicle"
        note="Find a vehicle, then open it to see its other movements on this operating day."
        paging="numbered"
        pageSize={10}
        searchMaxLength={16}
        searchPlaceholder="Part of a plate"
        load={load}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "plate",
            label: "Vehicle",
            cell: (row) => (
              <button type="button" className="text-button" onClick={() => setPicked(row)}>
                {row.plate}
              </button>
            ),
          },
          { key: "model", label: "Model", cell: (row) => row.model ?? "Not set" },
          { key: "status", label: "Status", cell: (row) => <StatusPill status={row.status} /> },
        ]}
      />
      {picked ? (
        <Modal wide title={`${picked.plate}: other movements`} onClose={() => setPicked(null)}>
          <RunsOfDay services={services} vehicleId={picked.id} day={day} />
        </Modal>
      ) : null}
    </>
  );
}

function RunsOfDay({
  services,
  vehicleId,
  day,
}: {
  services: OwnerServices;
  vehicleId: string;
  day: string;
}) {
  const runs = useResource(
    useCallback(
      (signal: AbortSignal) => services.noise.runs(vehicleId, day, signal),
      [services, vehicleId, day],
    ),
  );
  if (runs.loading) {
    return <Spinner label="Loading this vehicle's day" />;
  }
  if (runs.error || !runs.data) {
    return <ErrorNotice error={runs.error} retry={runs.reload} />;
  }

  return (
    <DataTable
      rows={runs.data.items}
      rowKey={(run: NoiseRunOut) => `${run.kind}:${run.started_at}`}
      empty={NO_RUNS}
      columns={[
        { key: "what", label: "Movement", cell: (run) => noiseRunLine(run) },
        { key: "place", label: "Place", cell: (run) => run.place },
        { key: "from", label: "Left", cell: (run) => formatTime(run.started_at) },
        { key: "distance", label: "Distance", cell: (run) => formatDistance(run.distance_m) },
      ]}
    />
  );
}
