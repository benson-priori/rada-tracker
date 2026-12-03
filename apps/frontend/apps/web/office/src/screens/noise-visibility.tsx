"use client";

import { ApiError } from "@rada/api-client";
import {
  type LayerOut,
  type LayersOut,
  type NoiseChoice,
  noiseChoice,
  type NoiseKind,
  noiseKindLabel,
  noiseShown,
  shownWord,
} from "@rada/trips";
import { PageTitle, Panel, Spinner } from "@rada/ui-web";
import { type Column, DataTable, ErrorNotice, useMutation, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";

type Choices = readonly { value: NoiseChoice; label: string }[];

interface Change {
  kind: NoiseKind;
  choice: NoiseChoice;
}

const PLATFORM_CHOICES: Choices = [
  { value: "show", label: "Show" },
  { value: "hide", label: "Hide" },
];

const FLEET_CHOICES: Choices = [
  { value: "follow", label: "Follow the default" },
  ...PLATFORM_CHOICES,
];

const KIND_COLUMN: Column<LayerOut> = {
  key: "kind",
  label: "Movement",
  cell: (item) => noiseKindLabel(item.kind),
};

const FLEET_COLUMNS: readonly Column<LayerOut>[] = [
  { key: "platform", label: "Default", cell: (item) => layerWord(item.platform, "Not set") },
  {
    key: "owner",
    label: "Owner's choice",
    cell: (item) => layerWord(item.owner, "Follows the office"),
  },
  { key: "shown", label: "Now", cell: (item) => shownWord(item.shown) },
];

const NOT_TRIPS =
  "Stage loops, yard moves and garage, car wash and fuel visits are never trips. They are not in trip counts, pay or report totals. This only decides whether they are listed. Every change goes in the audit log.";

const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";

function layerWord(shown: boolean | null, unset: string) {
  return shown === null ? unset : shownWord(shown);
}

/** The default every fleet follows until the fleet or its owner chooses otherwise. */
export default function NoiseVisibility({ services }: { services: OfficeServices }) {
  const load = useCallback((signal: AbortSignal) => services.noise.platform(signal), [services]);
  const save = useCallback(
    (change: Change) => services.noise.setPlatform(change.kind, change.choice === "show"),
    [services],
  );

  return (
    <>
      <PageTitle
        eyebrow="OTHER MOVEMENTS"
        title="What every fleet sees listed."
        description="The default for every fleet, until the office sets a value for a fleet or its owner chooses."
      />
      <Panel aria-label="Default for every fleet">
        <div className="panel-section">
          <p>{NOT_TRIPS}</p>
          <Layers
            load={load}
            save={save}
            layerOf={(item) => item.platform}
            choices={PLATFORM_CHOICES}
            choiceLabel="For every fleet"
          />
        </div>
      </Panel>
    </>
  );
}

/** One fleet's value, for the customer panel. An owner who has chosen keeps their choice. */
export function FleetNoise({ tenantId, services }: { tenantId: string; services: OfficeServices }) {
  const load = useCallback(
    (signal: AbortSignal) => services.noise.fleet(tenantId, signal),
    [services, tenantId],
  );
  const save = useCallback(
    (change: Change) => services.noise.setFleet(tenantId, change.kind, noiseShown(change.choice)),
    [services, tenantId],
  );

  return (
    <section className="panel-section" aria-label="Other movements for this fleet">
      <h3>Other movements</h3>
      <p>{NOT_TRIPS} If the owner has chosen, their choice stays in force.</p>
      <Layers
        load={load}
        save={save}
        layerOf={(item) => item.fleet}
        choices={FLEET_CHOICES}
        columns={FLEET_COLUMNS}
        choiceLabel="For this fleet"
      />
    </section>
  );
}

function Layers({
  load,
  save,
  layerOf,
  choices,
  columns = [],
  choiceLabel,
}: {
  load: (signal: AbortSignal) => Promise<LayersOut>;
  save: (change: Change) => Promise<LayersOut>;
  layerOf: (item: LayerOut) => boolean | null;
  choices: Choices;
  columns?: readonly Column<LayerOut>[];
  choiceLabel: string;
}) {
  const read = useResource(load);
  const mutation = useMutation(save);
  const [saved, setSaved] = useState<LayersOut | null>(null);
  const items = (saved ?? read.data)?.items;
  const change = async (next: Change) => {
    const result = await mutation.run(next);
    if (result.ok) {
      setSaved(result.value);
    }
  };
  const readAgain = () => {
    mutation.reset();
    setSaved(null);
    read.reload();
  };

  if (read.error) {
    return <ErrorNotice error={read.error} retry={read.reload} />;
  }
  if (!items) {
    return <Spinner label="Loading what is shown" />;
  }

  return (
    <>
      <DataTable
        rows={items}
        rowKey={(item) => item.kind}
        columns={[
          KIND_COLUMN,
          {
            key: "choice",
            label: choiceLabel,
            cell: (item) => (
              <select
                aria-label={`${choiceLabel}: ${noiseKindLabel(item.kind)}`}
                value={noiseChoice(layerOf(item))}
                disabled={mutation.pending}
                onChange={(event) =>
                  void change({ kind: item.kind, choice: event.target.value as NoiseChoice })
                }
              >
                {choices.map((choice) => (
                  <option key={choice.value} value={choice.value}>
                    {choice.label}
                  </option>
                ))}
              </select>
            ),
          },
          ...columns,
        ]}
      />
      {mutation.error ? (
        <ErrorNotice
          error={mutation.error}
          retry={uncertain(mutation.error) ? readAgain : undefined}
        />
      ) : null}
    </>
  );
}
