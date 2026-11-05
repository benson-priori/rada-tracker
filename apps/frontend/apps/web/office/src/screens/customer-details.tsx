"use client";

import { ApiError } from "@rada/api-client";
import type { FleetOut } from "@rada/contracts";
import { formatDate } from "@rada/format";
import { Button, DetailList, Notice, Panel, Spinner, StatusPill } from "@rada/ui-web";
import { ErrorNotice, Modal, StepUpForm, useMutation, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { FleetNoise } from "./noise-visibility";
import { fleetKindLabel } from "./onboarding";

const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";

/** Reads the fleet and its owner fresh; the list row shows until the fleet read arrives. */
export function CustomerDetails({
  customer,
  services,
  canEdit,
  canSetNoise,
  onClose,
}: {
  customer: FleetOut;
  services: OfficeServices;
  canEdit: boolean;
  canSetNoise: boolean;
  onClose: (changed: boolean) => void;
}) {
  const [changed, setChanged] = useState(false);
  const fleet = useResource(
    useCallback(
      (signal: AbortSignal) => services.customers.get(customer.id, signal),
      [services, customer.id],
    ),
  );
  const shown = fleet.data ?? customer;
  const owner = useResource(
    useCallback(
      (signal: AbortSignal) => services.identity.user(shown.owner_user_id, signal),
      [services, shown.owner_user_id],
    ),
  );
  const done = () => {
    setChanged(true);
    fleet.reload();
  };

  return (
    <Modal title={shown.name} wide onClose={() => onClose(changed)}>
      {fleet.error ? <ErrorNotice error={fleet.error} retry={fleet.reload} /> : null}
      <DetailList
        items={[
          { label: "Business type", value: fleetKindLabel(shown.kind) },
          { label: "Status", value: <StatusPill status={shown.status} /> },
          {
            label: "Owner",
            value: owner.loading ? <Spinner /> : (owner.data?.name ?? "Not available"),
          },
          { label: "Owner's mobile", value: owner.data?.phone ?? "Not available" },
          { label: "Account reference", value: shown.id },
          { label: "Joined", value: formatDate(shown.created_at) },
        ]}
      />
      {owner.error ? <ErrorNotice error={owner.error} retry={owner.reload} /> : null}
      {canEdit && fleet.data && shown.status !== "closed" ? (
        <FleetStatus fleet={shown} services={services} onDone={done} />
      ) : null}
      {canSetNoise ? <FleetNoise tenantId={customer.id} services={services} /> : null}
    </Modal>
  );
}

function FleetStatus({
  fleet,
  services,
  onDone,
}: {
  fleet: FleetOut;
  services: OfficeServices;
  onDone: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const target = fleet.status === "active" ? "suspended" : "active";
  const mutation = useMutation(
    useCallback(
      () => services.fleetCommands.setStatus(fleet.id, target),
      [services, fleet.id, target],
    ),
  );
  const apply = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      setConfirming(false);
      onDone();
    }
  };
  const cancel = () => {
    mutation.reset();
    setConfirming(false);
  };
  const stepUpRequired =
    mutation.error instanceof ApiError && mutation.error.code === "step_up_required";
  const action = target === "suspended" ? "Suspend fleet" : "Reactivate fleet";

  return (
    <Panel aria-label="Account status">
      <div className="panel-section">
        <div className="section-heading">
          <div>
            <h3>Account status</h3>
            <p>
              {target === "suspended"
                ? "Members can sign in and the fleet's work runs."
                : "Members are locked out until the fleet is reactivated."}
            </p>
          </div>
          {confirming ? null : (
            <Button
              className={target === "suspended" ? "danger compact" : "ghost compact"}
              onClick={() => setConfirming(true)}
            >
              {action}
            </Button>
          )}
        </div>
        {!confirming ? null : stepUpRequired ? (
          <StepUpForm
            verify={(code) => services.identity.stepUp("totp", code)}
            onVerified={() => void apply()}
            onCancel={cancel}
          />
        ) : (
          <>
            <Notice tone="warning">
              {target === "suspended"
                ? `Every member of ${fleet.name} is locked out and the fleet's work stops until it is reactivated. Members and vehicles are kept.`
                : `Members of ${fleet.name} can sign in again and the fleet's work resumes.`}{" "}
              This needs a fresh authenticator check and is written to the audit log.
            </Notice>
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
              <Button
                className={target === "suspended" ? "danger" : ""}
                disabled={mutation.pending}
                onClick={() => void apply()}
              >
                {mutation.pending ? "Saving…" : `Confirm: ${action.toLowerCase()}`}
              </Button>
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}
