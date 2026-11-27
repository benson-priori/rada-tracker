"use client";

import { ApiError } from "@rada/api-client";
import type { FleetOut, UserOut } from "@rada/contracts";
import { formatDate } from "@rada/format";
import { Button, DetailList, Notice, Panel, Spinner, StatusPill } from "@rada/ui-web";
import { ErrorNotice, Modal, useMutation, useResource } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { OfficeStepUp } from "./email-step-up";
import { FleetNoise } from "./noise-visibility";
import { fleetKindLabel } from "./onboarding";
import { OwnershipTransferPanel } from "./ownership-transfer";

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
  const ownerId = shown.owner_user_id;
  const owner = useResource(
    useCallback(
      (signal: AbortSignal) =>
        ownerId === null ? Promise.resolve(null) : services.identity.user(ownerId, signal),
      [services, ownerId],
    ),
  );
  const [editing, setEditing] = useState(false);
  const done = () => {
    setChanged(true);
    fleet.reload();
  };

  return (
    <Modal title={shown.owner_name ?? "Owner not set"} wide onClose={() => onClose(changed)}>
      {fleet.error ? <ErrorNotice error={fleet.error} retry={fleet.reload} /> : null}
      <DetailList
        items={[
          { label: "Fleet", value: shown.name },
          { label: "Business type", value: fleetKindLabel(shown.kind) },
          { label: "Status", value: <StatusPill status={shown.status} /> },
          {
            label: "Owner",
            value: owner.loading ? <Spinner /> : (owner.data?.name ?? "Not available"),
          },
          { label: "Owner's mobile", value: owner.data?.phone ?? "Not available" },
          { label: "Owner's email", value: owner.data?.email ?? "Not available" },
          { label: "Account reference", value: shown.id },
          { label: "Joined", value: formatDate(shown.created_at) },
        ]}
      />
      {owner.error ? <ErrorNotice error={owner.error} retry={owner.reload} /> : null}
      {canEdit && fleet.data ? (
        <div className="form-actions">
          <Button className="ghost compact" onClick={() => setEditing(true)}>
            Edit details
          </Button>
        </div>
      ) : null}
      {editing ? (
        <EditDetails
          fleet={shown}
          ownerName={owner.data?.name ?? ""}
          ownerEmail={owner.data?.email ?? ""}
          services={services}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            done();
            owner.reload();
          }}
        />
      ) : null}
      {canEdit && fleet.data && shown.status !== "closed" ? (
        <FleetStatus fleet={shown} services={services} onDone={done} />
      ) : null}
      {canEdit && fleet.data && owner.data ? (
        <OwnerSignIn
          owner={owner.data}
          services={services}
          onDone={() => {
            setChanged(true);
            owner.reload();
          }}
        />
      ) : null}
      <OwnershipTransferPanel tenantId={customer.id} services={services} canEdit={canEdit} />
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
  const [closing, setClosing] = useState(false);
  const target = closing ? "closed" : fleet.status === "active" ? "suspended" : "active";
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
    setClosing(false);
  };
  const stepUpRequired =
    mutation.error instanceof ApiError && mutation.error.code === "step_up_required";
  const action =
    target === "closed"
      ? "Close account"
      : target === "suspended"
        ? "Suspend fleet"
        : "Reactivate fleet";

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
            <div className="form-actions">
              <Button
                className={target === "suspended" ? "danger compact" : "ghost compact"}
                onClick={() => setConfirming(true)}
              >
                {action}
              </Button>
              <Button
                className="danger compact"
                onClick={() => {
                  setClosing(true);
                  setConfirming(true);
                }}
              >
                Close account
              </Button>
            </div>
          )}
        </div>
        {!confirming ? null : stepUpRequired ? (
          <OfficeStepUp services={services} onVerified={() => void apply()} onCancel={cancel} />
        ) : (
          <>
            <Notice tone="warning">
              {target === "closed"
                ? `Closing ${fleet.name} can't be undone from this screen. Every member is locked out and the fleet's work stops. Members and vehicles are kept.`
                : target === "suspended"
                  ? `Every member of ${fleet.name} is locked out and the fleet's work stops until it is reactivated. Members and vehicles are kept.`
                  : `Members of ${fleet.name} can sign in again and the fleet's work resumes.`}{" "}
              This needs a fresh email code check and is written to the audit log.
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

function EditDetails({
  fleet,
  ownerName,
  ownerEmail,
  services,
  onClose,
  onSaved,
}: {
  fleet: FleetOut;
  ownerName: string;
  ownerEmail: string;
  services: OfficeServices;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(fleet.name);
  const [owner, setOwner] = useState(ownerName);
  const [email, setEmail] = useState(ownerEmail);
  const mutation = useMutation(
    useCallback(
      () =>
        services.fleetCommands.update(fleet.id, {
          name,
          ownerName: owner,
          ownerEmail: email.trim() || null,
        }),
      [services, fleet.id, name, owner, email],
    ),
  );
  const save = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onSaved();
    }
  };
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void save();
  };
  const stepUpRequired =
    mutation.error instanceof ApiError && mutation.error.code === "step_up_required";

  return (
    <Modal title="Edit details" onClose={onClose} closeDisabled={mutation.pending}>
      {stepUpRequired ? (
        <OfficeStepUp
          services={services}
          onVerified={() => void save()}
          onCancel={mutation.reset}
        />
      ) : (
        <form noValidate onSubmit={submit}>
          <label>
            Fleet name
            <input
              required
              maxLength={120}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <label>
            Owner&apos;s name
            <input
              required
              maxLength={120}
              value={owner}
              onChange={(event) => setOwner(event.target.value)}
            />
          </label>
          <label>
            Owner&apos;s email
            <input
              type="email"
              maxLength={254}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <Notice>
            The owner changes their own mobile number in their app, under &quot;Change your phone
            number&quot;. Sign-in codes go to their email address.
          </Notice>
          {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
          <div className="form-actions">
            <Button className="ghost" onClick={onClose} disabled={mutation.pending}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.pending}>
              {mutation.pending ? "Saving…" : "Save"}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}

function OwnerSignIn({
  owner,
  services,
  onDone,
}: {
  owner: UserOut;
  services: OfficeServices;
  onDone: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const target = owner.status === "active" ? "disabled" : "active";
  const mutation = useMutation(
    useCallback(
      () => services.userCommands.setStatus(owner.id, target),
      [services, owner.id, target],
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
  const action = target === "disabled" ? "Disable owner sign-in" : "Re-enable owner sign-in";

  return (
    <Panel aria-label="Owner sign-in">
      <div className="panel-section">
        <div className="section-heading">
          <div>
            <h3>Owner sign-in: {owner.status === "active" ? "Active" : "Disabled"}</h3>
          </div>
          {confirming ? null : (
            <Button
              className={target === "disabled" ? "danger compact" : "ghost compact"}
              onClick={() => setConfirming(true)}
            >
              {action}
            </Button>
          )}
        </div>
        {!confirming ? null : stepUpRequired ? (
          <OfficeStepUp services={services} onVerified={() => void apply()} onCancel={cancel} />
        ) : (
          <>
            <Notice tone="warning">
              {target === "disabled"
                ? `${owner.name} is signed out everywhere and can't sign in until this is reversed.`
                : `${owner.name} can sign in again.`}{" "}
              This needs a fresh email code check and is written to the audit log.
            </Notice>
            {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
            <div className="form-actions">
              <Button className="ghost" disabled={mutation.pending} onClick={cancel}>
                Cancel
              </Button>
              <Button
                className={target === "disabled" ? "danger" : ""}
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
