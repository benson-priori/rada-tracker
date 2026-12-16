"use client";

import type { ListParams } from "@rada/contracts";
import { formatDistance, formatMoney } from "@rada/format";
import { Records } from "@rada/ui-web/client";
import { useCallback } from "react";

import type { OwnerServices } from "../services";

/** One page holds whole vehicles, each with a row a day, so a long period lists fewer vehicles at a time. */
const ROWS_PER_PAGE = 310;

export function VehicleReport({
  services,
  to,
  days,
}: {
  services: OwnerServices;
  to: string;
  days: number;
}) {
  const load = useCallback(
    async (params: ListParams, signal: AbortSignal) => {
      const { items, after_plate } = await services.reports.vehicles(
        {
          to,
          days,
          ...(params.limit
            ? { limit: Math.min(params.limit, Math.max(1, Math.floor(ROWS_PER_PAGE / days))) }
            : {}),
          ...(params.cursor ? { afterPlate: params.cursor } : {}),
        },
        signal,
      );

      return { items, next_cursor: after_plate === params.cursor ? null : after_plate };
    },
    [services, to, days],
  );

  return (
    <Records
      title="Vehicle breakdown"
      note={`${days === 1 ? "1 day" : `${days} days`} ending ${to} · each row is one vehicle's day`}
      paging="keyset"
      search={false}
      load={load}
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
  );
}
