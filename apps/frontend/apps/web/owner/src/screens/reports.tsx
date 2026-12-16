"use client";

import { can } from "@rada/access";
import type { Me } from "@rada/contracts";
import { formatDistance, formatMoney, spanDays, spanEnding } from "@rada/format";
import { Button, Metric, PageTitle, Panel, Spinner, TakingsChart } from "@rada/ui-web";
import { DataTable, DayBar, ErrorNotice, Pager, usePager, useResource } from "@rada/ui-web/client";
import { useCallback, useMemo } from "react";

import type { OwnerServices } from "../services";
import { TripExport } from "./trip-export";
import { useDays } from "./use-days";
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
  const { span, bounds, choose, day: to } = useDays(services, "reports", 7);
  const days = spanDays(span);
  const resource = useResource(
    useCallback(
      (signal: AbortSignal) => services.reports.list({ days, to }, signal),
      [services, days, to],
    ),
  );
  const latest = resource.data?.items.at(-1);
  const newestFirst = useMemo(
    () => (resource.data ? { items: [...resource.data.items].reverse(), next_cursor: null } : null),
    [resource.data],
  );
  const pager = usePager("window");
  const view = pager.settle(newestFirst);

  return (
    <>
      <PageTitle
        eyebrow="REPORTS"
        title="A clearer view of your days."
        description="Trips, distance and collections by operating day."
      >
        <DayBar range span={span} bounds={bounds} onChange={choose} />
        <div className="segment-control">
          {[1, 7, 31].map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={days === value}
              onClick={() => choose(spanEnding(to, value, bounds))}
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
            <h2>M-Pesa collected</h2>
            <span>
              {days === 1 ? "1 operating day" : `${days} operating days`} ending {to}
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
          rows={view.rows}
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
        <footer className="table-footer">
          <span>{view.summary}</span>
          <Pager
            label="Day by day"
            page={pager.page}
            last={view.last}
            size={pager.size}
            busy={resource.loading}
            onPage={view.goTo}
            onSize={pager.resize}
          />
        </footer>
      </Panel>
      <VehicleReport key={`vehicles:${to}:${days}`} services={services} to={to} days={days} />
      {!resource.loading && !resource.error && !demo && can(actor, "export") ? (
        <TripExport key={`export:${to}:${days}`} reports={services.reports} to={to} days={days} />
      ) : null}
    </>
  );
}
