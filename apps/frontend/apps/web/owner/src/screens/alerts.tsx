"use client";

import { can } from "@rada/access";
import { ApiError } from "@rada/api-client";
import type { AlertOut, ListParams, Me } from "@rada/contracts";
import { formatTime } from "@rada/format";
import { Button, PageTitle, StatusPill } from "@rada/ui-web";
import { ErrorNotice, Records, useMutation } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OwnerServices } from "../services";
import { AlertDetails } from "./alert-details";

function Acknowledge({
  alert,
  services,
  onSaved,
}: {
  alert: AlertOut;
  services: OwnerServices;
  onSaved: () => void;
}) {
  const mutation = useMutation(
    useCallback(() => services.alertCommands.acknowledge(alert.id), [services, alert.id]),
  );
  const requiresReview =
    mutation.error instanceof ApiError &&
    (mutation.error.outcome === "unknown" || mutation.error.status === 409);
  const acknowledge = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onSaved();
    }
  };

  return (
    <div>
      {mutation.error ? (
        <ErrorNotice error={mutation.error} retry={requiresReview ? onSaved : undefined} />
      ) : null}
      <Button
        className="ghost compact"
        disabled={mutation.pending || requiresReview || alert.status !== "open"}
        onClick={() => void acknowledge()}
      >
        {mutation.pending ? "Saving…" : "Acknowledge"}
      </Button>
    </div>
  );
}

export default function Alerts({ services, actor }: { services: OwnerServices; actor: Me }) {
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<AlertOut | null>(null);
  const [status, setStatus] = useState("open");
  const onSaved = useCallback(() => setRevision((value) => value + 1), []);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) =>
      services.alerts.list({ ...params, ...(status ? { status } : {}) }, signal),
    [services, status],
  );

  return (
    <>
      <PageTitle
        eyebrow="ALERTS"
        title="Know when something needs you."
        description="Payment gaps, tracker issues and other events across your fleet."
      />
      <Records
        title="Fleet alerts"
        paging="keyset"
        key={status}
        search={false}
        toolbar={
          <label>
            Alert status
            <select
              aria-label="Alert status"
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="open">Open</option>
              <option value="acknowledged">Acknowledged</option>
              <option value="resolved">Resolved</option>
              <option value="">All statuses</option>
            </select>
          </label>
        }
        revision={revision}
        load={load}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "alert",
            label: "Alert",
            cell: (row) => (
              <>
                <button type="button" className="text-button" onClick={() => setSelected(row)}>
                  {row.title}
                </button>
                <small>{row.body}</small>
              </>
            ),
          },
          {
            key: "vehicle",
            label: "Vehicle",
            cell: (row) => row.plate ?? "Fleet",
          },
          {
            key: "time",
            label: "Raised",
            cell: (row) => formatTime(row.raised_at),
          },
          {
            key: "severity",
            label: "Priority",
            cell: (row) => <StatusPill status={row.severity} />,
          },
          {
            key: "status",
            label: "Status",
            cell: (row) => <StatusPill status={row.status} />,
          },
          ...(can(actor, "alerts_manage")
            ? [
                {
                  key: "action",
                  label: "Action",
                  cell: (row: AlertOut) => (
                    <Acknowledge alert={row} services={services} onSaved={onSaved} />
                  ),
                },
              ]
            : []),
        ]}
      />
      {selected ? <AlertDetails alert={selected} onClose={() => setSelected(null)} /> : null}
    </>
  );
}
