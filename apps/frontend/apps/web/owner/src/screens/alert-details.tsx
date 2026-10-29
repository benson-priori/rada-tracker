"use client";

import type { AlertOut } from "@rada/contracts";
import { formatDate, formatTime } from "@rada/format";
import { DetailList, StatusPill } from "@rada/ui-web";
import { Modal } from "@rada/ui-web/client";

function timestamp(value: string): string {
  return `${formatDate(value)} · ${formatTime(value)}`;
}

export function AlertDetails({ alert, onClose }: { alert: AlertOut; onClose: () => void }) {
  return (
    <Modal title={alert.title} onClose={onClose}>
      <p>{alert.body}</p>
      <DetailList
        items={[
          { label: "Vehicle", value: alert.plate ?? "Fleet-wide alert" },
          { label: "Priority", value: <StatusPill status={alert.severity} /> },
          { label: "Status", value: <StatusPill status={alert.status} /> },
          { label: "Kind", value: alert.kind.replaceAll("_", " ") },
          { label: "Occurrences", value: alert.occurrences },
          { label: "Raised", value: timestamp(alert.raised_at) },
          { label: "Last seen", value: timestamp(alert.last_seen_at) },
          {
            label: "Acknowledged",
            value: alert.acknowledged_at ? timestamp(alert.acknowledged_at) : "Not acknowledged",
          },
          {
            label: "Resolved",
            value: alert.resolved_at ? timestamp(alert.resolved_at) : "Not resolved",
          },
          { label: "Alert reference", value: alert.id },
        ]}
      />
    </Modal>
  );
}
