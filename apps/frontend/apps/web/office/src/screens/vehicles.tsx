"use client";

import { isSuperAdmin } from "@rada/access";
import { ApiError } from "@rada/api-client";
import type { ListParams, Me, StaffVehicleOut } from "@rada/contracts";
import { REASSIGN_REASON_MAX, reassignConsequence, reassignReasonGiven } from "@rada/fleet";
import { formatDate, paymentTargetLabel } from "@rada/format";
import { Button, DetailList, Notice, PageTitle, Panel, Spinner, StatusPill } from "@rada/ui-web";
import { ErrorNotice, Modal, Records, useMutation, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { OfficeStepUp } from "./email-step-up";

const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";
const needsStepUp = (error: unknown) =>
  error instanceof ApiError && error.code === "step_up_required";

/** Shown to a super admin only; the API checks the same thing again on every call. */
function ReassignToFleet({
  vehicle,
  services,
  onDone,
}: {
  vehicle: StaffVehicleOut;
  services: OfficeServices;
  onDone: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [tenantId, setTenantId] = useState("");
  const [reason, setReason] = useState("");
  const fleets = useResource(
    useCallback(
      (signal: AbortSignal) =>
        open
          ? services.customers.list({ status: "active", ...(search ? { q: search } : {}) }, signal)
          : Promise.resolve(null),
      [services, open, search],
    ),
  );
  const mutation = useMutation(
    useCallback(
      (input: { tenantId: string; reason: string }) =>
        services.vehicleCommands.reassign(vehicle.id, input.tenantId, input.reason),
      [services, vehicle.id],
    ),
  );
  const options = (fleets.data?.items ?? []).filter((fleet) => fleet.id !== vehicle.tenant_id);
  const chosen = options.find((fleet) => fleet.id === tenantId);
  const ready = Boolean(chosen) && reassignReasonGiven(reason);
  const cancel = () => {
    mutation.reset();
    setOpen(false);
  };
  const move = async () => {
    if (!chosen || !ready) {
      return;
    }
    const result = await mutation.run({ tenantId: chosen.id, reason: reason.trim() });
    if (result.ok) {
      setOpen(false);
      onDone();
    }
  };

  return (
    <section className="panel-section" aria-label="Move to another fleet">
      <div className="section-heading">
        <div>
          <h4>Move to another fleet</h4>
          <p>Move {vehicle.plate} and its tracker to a different customer&apos;s fleet.</p>
        </div>
        {open ? null : (
          <Button className="ghost compact" onClick={() => setOpen(true)}>
            Move to another fleet
          </Button>
        )}
      </div>
      {!open ? null : needsStepUp(mutation.error) ? (
        <OfficeStepUp services={services} onVerified={() => void move()} onCancel={cancel} />
      ) : (
        <>
          <form
            role="search"
            className="field-row"
            onSubmit={(event) => {
              event.preventDefault();
              setTenantId("");
              setSearch(query.trim());
            }}
          >
            <label>
              Find a fleet
              <input
                type="search"
                maxLength={100}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <Button className="ghost" type="submit">
              Search
            </Button>
          </form>
          {fleets.error ? <ErrorNotice error={fleets.error} retry={fleets.reload} /> : null}
          {fleets.loading ? <Spinner label="Loading active fleets" /> : null}
          <label>
            New fleet
            <select
              value={tenantId}
              disabled={mutation.pending || !options.length}
              onChange={(event) => setTenantId(event.target.value)}
            >
              <option value="">
                {fleets.data && !options.length
                  ? "No other active fleet matches"
                  : "Choose a fleet"}
              </option>
              {options.map((fleet) => (
                <option key={fleet.id} value={fleet.id}>
                  {fleet.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Why it is moving
            <input
              maxLength={REASSIGN_REASON_MAX}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          {chosen ? (
            <Notice tone="warning">
              {reassignConsequence(vehicle.plate, chosen.name, vehicle.tenant_name)} This needs a
              fresh email code check and is written to the audit log.
            </Notice>
          ) : null}
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onDone : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={cancel}>
              Cancel
            </Button>
            <Button disabled={mutation.pending || !ready} onClick={() => void move()}>
              {mutation.pending ? "Moving…" : "Confirm the move"}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}

function VehicleDetails({
  vehicle,
  services,
  canReassign,
  onChanged,
  onClose,
}: {
  vehicle: StaffVehicleOut;
  services: OfficeServices;
  canReassign: boolean;
  onChanged: () => void;
  onClose: () => void;
}) {
  return (
    <Modal title={vehicle.plate} onClose={onClose} wide>
      <DetailList
        items={[
          { label: "Fleet", value: vehicle.tenant_name ?? "Not available" },
          { label: "Status", value: <StatusPill status={vehicle.status} /> },
          { label: "Model", value: vehicle.model ?? "Not set" },
          { label: "Seats", value: vehicle.seats ?? "Not set" },
          { label: "Tracker IMEI", value: vehicle.current_imei ?? "No tracker linked" },
          { label: "Tracker linked", value: formatDate(vehicle.device_since) },
          {
            label: "Payment target",
            value: paymentTargetLabel(vehicle.payment_target_kind, vehicle.payment_target_ref),
          },
          { label: "Vehicle reference", value: vehicle.id },
          { label: "Added", value: formatDate(vehicle.created_at) },
        ]}
      />
      {canReassign ? (
        <Panel>
          <div className="panel-heading">
            <div>
              <h3>Fleet</h3>
              <span>Every change is checked by Rada and recorded in the audit log</span>
            </div>
          </div>
          <ReassignToFleet
            vehicle={vehicle}
            services={services}
            onDone={() => {
              onChanged();
              onClose();
            }}
          />
        </Panel>
      ) : null}
    </Modal>
  );
}

export default function Vehicles({ services, actor }: { services: OfficeServices; actor: Me }) {
  const [selected, setSelected] = useState<StaffVehicleOut | null>(null);
  const [status, setStatus] = useState("");
  const [revision, setRevision] = useState(0);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) =>
      services.vehicles.list({ ...params, ...(status ? { status } : {}) }, signal),
    [services, status],
  );

  return (
    <>
      <PageTitle
        eyebrow="VEHICLES"
        title="Every vehicle, and the fleet it belongs to."
        description="Search by plate across customer fleets, and review a vehicle's tracker and payment target."
      />
      <Records
        key={status}
        title="Vehicles"
        paging="numbered"
        searchMaxLength={16}
        searchPlaceholder="Part of a plate"
        load={load}
        revision={revision}
        rowKey={(row) => row.id}
        toolbar={
          <label>
            Vehicle status
            <select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">All statuses</option>
              {["active", "sold", "retired"].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
        }
        columns={[
          {
            key: "plate",
            label: "Vehicle",
            cell: (row) => (
              <button type="button" className="text-button" onClick={() => setSelected(row)}>
                {row.plate}
              </button>
            ),
          },
          { key: "fleet", label: "Fleet", cell: (row) => row.tenant_name ?? "Not available" },
          { key: "model", label: "Model", cell: (row) => row.model ?? "Not set" },
          { key: "status", label: "Status", cell: (row) => <StatusPill status={row.status} /> },
          {
            key: "tracker",
            label: "Tracker",
            cell: (row) => row.current_imei ?? "No tracker linked",
          },
          { key: "added", label: "Added", cell: (row) => formatDate(row.created_at) },
        ]}
      />
      {selected ? (
        <VehicleDetails
          key={selected.id}
          vehicle={selected}
          services={services}
          canReassign={isSuperAdmin(actor)}
          onChanged={() => setRevision((value) => value + 1)}
          onClose={() => setSelected(null)}
        />
      ) : null}
    </>
  );
}
