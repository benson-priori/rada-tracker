"use client";

import { formatDistance, formatMoney } from "@rada/format";
import { Button, Panel, Spinner } from "@rada/ui-web";
import { DataTable, ErrorNotice, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OwnerServices } from "../services";

export function VehicleReport({
  services,
  to,
  days,
}: {
  services: OwnerServices;
  to: string;
  days: number;
}) {
  const [history, setHistory] = useState<string[]>([]);
  const afterPlate = history.at(-1);
  const resource = useResource(
    useCallback(
      (signal: AbortSignal) =>
        services.reports.vehicles({ to, days, ...(afterPlate ? { afterPlate } : {}) }, signal),
      [services, to, days, afterPlate],
    ),
  );
  const next = resource.data?.after_plate;

  return (
    <Panel>
      <div className="panel-heading">
        <div>
          <h2>Vehicle breakdown</h2>
          <span>Period ending {to} · up to 25 vehicles per page</span>
        </div>
      </div>
      {resource.loading ? (
        <Spinner label="Loading vehicle breakdown" />
      ) : resource.error ? (
        <ErrorNotice error={resource.error} retry={resource.reload} />
      ) : (
        <DataTable
          rows={resource.data?.items ?? []}
          rowKey={(row) => `${row.vehicle_id}:${row.day}`}
          columns={[
            { key: "plate", label: "Vehicle", cell: (row) => <strong>{row.plate}</strong> },
            { key: "day", label: "Operating day", cell: (row) => row.day },
            { key: "trips", label: "Trips", cell: (row) => row.trips },
            {
              key: "distance",
              label: "Distance",
              cell: (row) => (
                <>
                  {formatDistance(row.km_m)}
                  <small>{row.km_source ?? "Source not reported"}</small>
                </>
              ),
            },
            { key: "expected", label: "Expected", cell: (row) => formatMoney(row.expected_cents) },
            { key: "mpesa", label: "M-Pesa", cell: (row) => formatMoney(row.taken_cents) },
            { key: "cash", label: "Cash handed in", cell: (row) => formatMoney(row.cash_cents) },
            {
              key: "efficiency",
              label: "M-Pesa / km",
              cell: (row) => formatMoney(row.cents_per_km),
            },
          ]}
        />
      )}
      <footer className="table-footer">
        <span>Page {history.length + 1}</span>
        <div>
          <Button
            className="ghost"
            disabled={resource.loading || !history.length}
            onClick={() => setHistory((value) => value.slice(0, -1))}
          >
            ← Previous vehicles
          </Button>
          <Button
            className="ghost"
            disabled={resource.loading || !next || next === afterPlate}
            onClick={() => {
              if (next) {
                setHistory((value) => [...value, next]);
              }
            }}
          >
            Next vehicles →
          </Button>
        </div>
      </footer>
    </Panel>
  );
}
