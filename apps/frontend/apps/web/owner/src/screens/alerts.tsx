"use client";

import { useCallback, useState } from "react";
import type { AlertsAlert, Me, ListParams } from "@rada/contracts";
import { Button, PageTitle, StatusPill } from "@rada/ui-web";
import { ErrorNotice, Records, useMutation } from "@rada/ui-web/client";
import { formatTime } from "@rada/format";
import type { OwnerServices } from "../services";
function Acknowledge({
  alert,
  services,
  onSaved
}: {
  alert: AlertsAlert;
  services: OwnerServices;
  onSaved: () => void;
}) {
  const mutation = useMutation(useCallback(() => services.alertCommands.acknowledge(alert.id), [services, alert.id]));
  const acknowledge = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) onSaved();
  };
  return <div>
  {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
  <Button className="ghost compact" disabled={mutation.pending || alert.status !== "open"} onClick={() => void acknowledge()}>
    {mutation.pending ? "Saving…" : "Acknowledge"}
  </Button>
</div>;
}
export default function Alerts({
  services,
  actor
}: {
  services: OwnerServices;
  actor: Me;
}) {
  const [revision, setRevision] = useState(0);
  const onSaved = useCallback(() => setRevision(value => value + 1), []);
  const load = useCallback((params: ListParams, signal: AbortSignal) => services.alerts.list(params, signal), [services]);
  return <>
  <PageTitle eyebrow="ALERTS" title="Know when something needs you." description="Payment gaps, tracker issues and other events across your fleet." />
  <Records title="Fleet alerts" revision={revision} load={load} rowKey={row => row.id} columns={[{
      key: "alert",
      label: "Alert",
      cell: row => <>
    <strong>
      {row.title}
    </strong>
    <small>
      {row.body}
    </small>
  </>
    }, {
      key: "vehicle",
      label: "Vehicle",
      cell: row => row.plate ?? "Fleet"
    }, {
      key: "time",
      label: "Raised",
      cell: row => formatTime(row.raised_at)
    }, {
      key: "severity",
      label: "Priority",
      cell: row => <StatusPill status={row.severity} />
    }, {
      key: "status",
      label: "Status",
      cell: row => <StatusPill status={row.status} />
    }, ...(actor.permissions.includes("alerts_manage") ? [{
      key: "action",
      label: "Action",
      cell: (row: AlertsAlert) => <Acknowledge alert={row} services={services} onSaved={onSaved} />
    }] : [])]} />
</>;
}
