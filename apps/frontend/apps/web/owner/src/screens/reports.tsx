"use client";

import { can } from "@rada/access";
import type { Me } from "@rada/contracts";
import { formatDistance, formatMoney, operatingDay } from "@rada/format";
import { reportEndDate } from "@rada/reports";
import { Button, Metric, PageTitle, Panel, Spinner, TakingsChart } from "@rada/ui-web";
import { DataTable, ErrorNotice, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OwnerServices } from "../services";
import { TripExport } from "./trip-export";
import { VehicleReport } from "./vehicle-report";

export default function Reports({
  services,
  actor,
  demo,
}: {
  services: OwnerServices;
  actor: Me;
  demo?: boolean;
}) {
  const [today] = useState(() => operatingDay(new Date()));
  const [to, setTo] = useState(today);
  const [days, setDays] = useState(7);
  const resource = useResource(
    useCallback(
      (signal: AbortSignal) => services.reports.list({ days, to }, signal),
      [services, days, to],
    ),
  );
  const latest = resource.data?.items.at(-1);

  return (
    <>
      <PageTitle
        eyebrow="REPORTS"
        title="A clearer view of your days."
        description="Trips, distance and collections by operating day."
      >
        <label>
          Period ending
          <input
            type="date"
            value={to}
            max={today}
            required
            onChange={(event) => {
              const chosen = reportEndDate(event.target.value, today);
              if (chosen) {
                setTo(chosen);
              }
            }}
          />
        </label>
        <div className="segment-control">
          {[1, 7, 31].map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={days === value}
              onClick={() => setDays(value)}
            >
              {value === 1 ? "1 day" : `${value} days`}
            </button>
          ))}
        </div>
        <Button className="ghost" onClick={resource.reload}>
          Refresh
        </Button>
      </PageTitle>
      <div className="metric-grid">
        <Metric label="Latest operating day" value={latest?.day ?? "—"} />
        <Metric label="Trips on latest day" value={latest?.trips ?? "—"} />
        <Metric
          label="Latest M-Pesa collections"
          value={latest ? formatMoney(latest.taken_cents) : "—"}
        />
        <Metric label="Latest distance" value={latest ? formatDistance(latest.km_m) : "—"} />
      </div>
      <Panel>
        <div className="panel-heading">
          <div>
            <h2>M-Pesa collected each day</h2>
            <span>
              Selected period · up to {days === 1 ? "1 operating day" : `${days} operating days`}{" "}
              ending {to}
            </span>
          </div>
        </div>
        {resource.error ? (
          <ErrorNotice error={resource.error} retry={resource.reload} />
        ) : resource.loading ? (
          <div className="loading-area">
            <Spinner />
          </div>
        ) : (
          <TakingsChart days={resource.data?.items ?? []} />
        )}
      </Panel>
      <Panel>
        <div className="panel-heading">
          <h2>Day by day</h2>
        </div>
        <DataTable
          rows={resource.data?.items ?? []}
          rowKey={(row) => row.day}
          columns={[
            {
              key: "day",
              label: "Operating day",
              cell: (row) => row.day,
            },
            {
              key: "trips",
              label: "Trips",
              cell: (row) => row.trips,
            },
            {
              key: "km",
              label: "Distance",
              cell: (row) => (
                <>
                  {formatDistance(row.km_m)}
                  <small>{row.km_source ?? "Source not reported"}</small>
                </>
              ),
            },
            {
              key: "expected",
              label: "Expected",
              cell: (row) => formatMoney(row.expected_cents),
            },
            {
              key: "taken",
              label: "M-Pesa",
              cell: (row) => formatMoney(row.taken_cents),
            },
            {
              key: "efficiency",
              label: "M-Pesa / km",
              cell: (row) => formatMoney(row.cents_per_km),
            },
            {
              key: "cash",
              label: "Cash handed in",
              cell: (row) => formatMoney(row.cash_cents),
            },
          ]}
        />
      </Panel>
      <VehicleReport key={`vehicles:${to}:${days}`} services={services} to={to} days={days} />
      {!resource.loading && !resource.error && !demo && can(actor, "export") ? (
        <TripExport key={`export:${to}:${days}`} reports={services.reports} to={to} days={days} />
      ) : null}
    </>
  );
}
