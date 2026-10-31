"use client";

import type { TrackerOut } from "@rada/contracts";
import { formatDate, formatTime } from "@rada/format";
import { DetailList, Panel, Spinner, StatusPill } from "@rada/ui-web";
import { DataTable, ErrorNotice, Modal, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { TrackerActions } from "./tracker-actions";

export function TrackerDetails({
  tracker: initial,
  services,
  canEdit,
  onChanged,
  onClose,
}: {
  tracker: TrackerOut;
  services: OfficeServices;
  canEdit: boolean;
  onChanged: () => void;
  onClose: () => void;
}) {
  const [tracker, setTracker] = useState(initial);
  const [refreshError, setRefreshError] = useState<unknown>(null);
  const commands = useResource(
    useCallback(
      (signal: AbortSignal) => services.devices.commands(tracker.imei, signal),
      [services, tracker.imei],
    ),
  );
  const refresh = useCallback(async () => {
    onChanged();
    try {
      setTracker(await services.devices.get(initial.imei));
      setRefreshError(null);
    } catch (error) {
      setRefreshError(error);
    }
  }, [initial.imei, onChanged, services]);

  return (
    <Modal title={`Tracker ${tracker.imei}`} onClose={onClose} wide>
      {refreshError ? <ErrorNotice error={refreshError} retry={() => void refresh()} /> : null}
      <DetailList
        items={[
          { label: "Model", value: tracker.model },
          { label: "Vehicle", value: tracker.plate ?? "Not fitted" },
          { label: "Inventory status", value: <StatusPill status={tracker.status} /> },
          {
            label: "Connection",
            value: <StatusPill status={tracker.online ? "online" : "offline"} />,
          },
          { label: "Firmware", value: tracker.firmware },
          { label: "Profile", value: tracker.profile },
          { label: "SIM ICCID", value: tracker.sim_iccid },
          { label: "Attested SIM", value: tracker.attested_iccid },
          {
            label: "SIM matches",
            value:
              tracker.sim_matches === null
                ? "Not verified"
                : tracker.sim_matches
                  ? "Matches expected SIM"
                  : "SIM mismatch",
          },
          { label: "Attested", value: formatDate(tracker.attested_at) },
          {
            label: "Quarantine",
            value: tracker.quarantined
              ? "Quarantined — positions are not trusted"
              : "Not quarantined",
          },
          { label: "Commissioned", value: formatDate(tracker.commissioned_at) },
          { label: "First report", value: formatDate(tracker.first_seen) },
          {
            label: "Last report",
            value: `${formatDate(tracker.last_seen)} · ${formatTime(tracker.last_seen)}`,
          },
          { label: "Added to inventory", value: formatDate(tracker.created_at) },
        ]}
      />
      {canEdit ? (
        <TrackerActions
          key={`${tracker.quarantined}:${tracker.commissioned_at ?? ""}`}
          tracker={tracker}
          services={services}
          onDone={() => void refresh()}
        />
      ) : null}
      <Panel>
        <div className="panel-heading">
          <div>
            <h3>Command history</h3>
            <span>Latest 50 commands · sensitive parameters are masked by Rada</span>
          </div>
        </div>
        {commands.loading ? (
          <div className="loading-area">
            <Spinner label="Loading command history" />
          </div>
        ) : commands.error ? (
          <ErrorNotice error={commands.error} retry={commands.reload} />
        ) : (
          <DataTable
            empty={{
              title: "No commands yet",
              detail: "Commands sent to this tracker will appear here.",
            }}
            rows={commands.data?.items ?? []}
            rowKey={(row) => String(row.id)}
            columns={[
              { key: "command", label: "Command", cell: (row) => <code>{row.command}</code> },
              { key: "status", label: "Status", cell: (row) => <StatusPill status={row.status} /> },
              { key: "source", label: "Source", cell: (row) => row.source },
              { key: "sent", label: "Sent", cell: (row) => formatTime(row.sent_at) },
              { key: "response", label: "Response", cell: (row) => row.response ?? "No response" },
            ]}
          />
        )}
      </Panel>
    </Modal>
  );
}
