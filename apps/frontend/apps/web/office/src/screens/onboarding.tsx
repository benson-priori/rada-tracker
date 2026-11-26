"use client";

import { ApiError } from "@rada/api-client";
import { type FleetOut, type ListParams, normaliseEmail, type UserOut } from "@rada/contracts";
import { formatDate } from "@rada/format";
import type { OnboardOwner } from "@rada/identity";
import type { CreateFleet } from "@rada/tenancy";
import { Button, DetailList, Notice } from "@rada/ui-web";
import { ErrorNotice, Modal, Records, useMutation } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useState } from "react";

import type { OfficeServices } from "../services";

export const FLEET_KINDS: readonly { value: FleetOut["kind"]; label: string }[] = [
  { value: "sacco", label: "SACCO" },
  { value: "group", label: "Group of owners" },
  { value: "owner", label: "Single owner" },
];

export const fleetKindLabel = (kind: FleetOut["kind"]) =>
  FLEET_KINDS.find((item) => item.value === kind)?.label ?? kind;

const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";

type Stage =
  | { step: "owner" }
  | { step: "fleet"; owner: UserOut }
  | { step: "done"; owner: UserOut; fleet: FleetOut };

/** Office onboarding on the tracking path: the owner first, then their fleet. An owner left without a fleet (the
 *  window closed, or the fleet step failed) is finished later by choosing "Existing owner". */
export function OnboardCustomer({
  services,
  onClose,
}: {
  services: OfficeServices;
  onClose: (changed: boolean) => void;
}) {
  const [stage, setStage] = useState<Stage>({ step: "owner" });
  const [leaving, setLeaving] = useState(false);
  const close = () => {
    if (stage.step === "fleet") {
      setLeaving(true);
    } else {
      onClose(stage.step === "done");
    }
  };

  return (
    <Modal title="Onboard a customer" onClose={close}>
      <p className="muted">
        {stage.step === "owner"
          ? "Step 1 of 2: the fleet's owner."
          : stage.step === "fleet"
            ? "Step 2 of 2: the fleet."
            : "Onboarding complete."}
      </p>
      {leaving && stage.step === "fleet" ? (
        <Notice tone="warning">
          <p>
            {stage.owner.name ?? "The owner"}&apos;s account stays without a fleet. Finish later
            with &quot;Existing owner&quot;.
          </p>
          <div className="form-actions">
            <Button onClick={() => setLeaving(false)}>Keep going</Button>
            <Button className="ghost" onClick={() => onClose(false)}>
              Close
            </Button>
          </div>
        </Notice>
      ) : null}
      {stage.step === "owner" ? (
        <OwnerStep services={services} onOwner={(owner) => setStage({ step: "fleet", owner })} />
      ) : stage.step === "fleet" ? (
        <FleetStep
          services={services}
          owner={stage.owner}
          onFleet={(fleet) => setStage({ step: "done", owner: stage.owner, fleet })}
          onReload={() => onClose(true)}
        />
      ) : (
        <Onboarded owner={stage.owner} fleet={stage.fleet} onDone={() => onClose(true)} />
      )}
    </Modal>
  );
}

function OwnerStep({
  services,
  onOwner,
}: {
  services: OfficeServices;
  onOwner: (owner: UserOut) => void;
}) {
  const [mode, setMode] = useState<"new" | "existing">("new");

  return (
    <>
      <fieldset className="choice-group">
        <legend>Owner</legend>
        <label>
          <input
            type="radio"
            name="onboard-owner-mode"
            checked={mode === "new"}
            onChange={() => setMode("new")}
          />
          New owner
        </label>
        <label>
          <input
            type="radio"
            name="onboard-owner-mode"
            checked={mode === "existing"}
            onChange={() => setMode("existing")}
          />
          Existing owner
        </label>
      </fieldset>
      {mode === "new" ? (
        <NewOwner services={services} onOwner={onOwner} onFind={() => setMode("existing")} />
      ) : (
        <ExistingOwner services={services} onOwner={onOwner} />
      )}
    </>
  );
}

function NewOwner({
  services,
  onOwner,
  onFind,
}: {
  services: OfficeServices;
  onOwner: (owner: UserOut) => void;
  onFind: () => void;
}) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [invalid, setInvalid] = useState(false);
  const mutation = useMutation(
    useCallback((input: OnboardOwner) => services.userCommands.createOwner(input), [services]),
  );
  const lost = uncertain(mutation.error);
  const edit = (set: (value: string) => void) => (value: string) => {
    set(value);
    setInvalid(false);
    mutation.reset();
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const normalisedEmail = normaliseEmail(email);
    if (!name.trim() || !phone.trim() || !normalisedEmail) {
      setInvalid(true);

      return;
    }
    const result = await mutation.run({
      name: name.trim(),
      phone: phone.trim(),
      email: normalisedEmail,
    });
    if (result.ok) {
      onOwner(result.value);
    }
  };

  return (
    <form noValidate onSubmit={(event) => void submit(event)}>
      <fieldset disabled={mutation.pending || lost}>
        <label>
          Owner&apos;s full name
          <input
            required
            autoComplete="off"
            maxLength={80}
            value={name}
            onChange={(event) => edit(setName)(event.target.value)}
          />
        </label>
        <label>
          Mobile number
          <input
            required
            type="tel"
            inputMode="tel"
            autoComplete="off"
            maxLength={20}
            placeholder="0712 345 678"
            value={phone}
            onChange={(event) => edit(setPhone)(event.target.value)}
          />
        </label>
        <label>
          Email
          <input
            required
            type="email"
            autoComplete="off"
            maxLength={254}
            placeholder="owner@example.com"
            value={email}
            onChange={(event) => edit(setEmail)(event.target.value)}
          />
        </label>
      </fieldset>
      <Notice>
        The owner signs in with a one-time code sent to this email address, so check it with them
        before saving.
      </Notice>
      {invalid ? (
        <Notice tone="error">
          Enter the owner&apos;s name, mobile number and a valid email address.
        </Notice>
      ) : null}
      {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
      {lost ? (
        <Notice tone="warning">
          <p>The owner may have been created. Look for them before trying again.</p>
          <Button className="ghost" onClick={onFind}>
            Find the owner
          </Button>
        </Notice>
      ) : null}
      <div className="form-actions">
        <Button type="submit" disabled={mutation.pending || lost}>
          {mutation.pending ? "Creating owner…" : "Create owner and continue"}
        </Button>
      </div>
    </form>
  );
}

function ExistingOwner({
  services,
  onOwner,
}: {
  services: OfficeServices;
  onOwner: (owner: UserOut) => void;
}) {
  const [chosen, setChosen] = useState<UserOut | null>(null);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) =>
      services.identity.owners({ ...params, status: "active" }, signal),
    [services],
  );

  return (
    <>
      <p className="muted">Search by name, or by any part of a mobile number.</p>
      <Records
        title="Active owner accounts"
        paging="numbered"
        load={load}
        rowKey={(row) => row.id}
        searchMaxLength={100}
        columns={[
          {
            key: "owner",
            label: "Owner",
            cell: (row) => (
              <label>
                <input
                  type="radio"
                  name="onboard-owner"
                  checked={chosen?.id === row.id}
                  aria-label={`${row.name ?? "Unnamed owner"}, ${row.phone ?? "no mobile number"}`}
                  onChange={() => setChosen(row)}
                />
                <span>
                  {row.name ?? "Unnamed owner"}
                  <small>{row.phone ?? "No mobile number"}</small>
                </span>
              </label>
            ),
          },
          { key: "created", label: "Created", cell: (row) => formatDate(row.created_at) },
        ]}
      />
      <div className="form-actions">
        <Button disabled={!chosen} onClick={() => chosen && onOwner(chosen)}>
          Continue with this owner
        </Button>
      </div>
    </>
  );
}

function FleetStep({
  services,
  owner,
  onFleet,
  onReload,
}: {
  services: OfficeServices;
  owner: UserOut;
  onFleet: (fleet: FleetOut) => void;
  onReload: () => void;
}) {
  const [kind, setKind] = useState<FleetOut["kind"] | "">("");
  const [name, setName] = useState("");
  const [invalid, setInvalid] = useState(false);
  const mutation = useMutation(
    useCallback((input: CreateFleet) => services.fleetCommands.create(input), [services]),
  );
  const lost = uncertain(mutation.error);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!kind || !name.trim()) {
      setInvalid(true);

      return;
    }
    const result = await mutation.run({ kind, name: name.trim(), ownerUserId: owner.id });
    if (result.ok) {
      onFleet(result.value);
    }
  };

  return (
    <form noValidate onSubmit={(event) => void submit(event)}>
      <DetailList
        items={[
          { label: "Owner", value: owner.name ?? "Unnamed owner" },
          { label: "Mobile", value: owner.phone },
          { label: "Email", value: owner.email },
        ]}
      />
      <fieldset disabled={mutation.pending || lost}>
        <label>
          Business type
          <select
            required
            value={kind}
            onChange={(event) => {
              setKind(event.target.value as FleetOut["kind"] | "");
              setInvalid(false);
              mutation.reset();
            }}
          >
            <option value="">Choose a business type</option>
            {FLEET_KINDS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Fleet name
          <input
            required
            autoComplete="off"
            maxLength={120}
            value={name}
            onChange={(event) => {
              setName(event.target.value);
              setInvalid(false);
              mutation.reset();
            }}
          />
        </label>
      </fieldset>
      <Notice>
        {owner.name ?? "The owner"} becomes the fleet&apos;s only owner. After signing in they add
        vehicles and link trackers.
      </Notice>
      {invalid ? <Notice tone="error">Choose a business type and name the fleet.</Notice> : null}
      {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
      {lost ? (
        <Notice tone="warning">
          <p>The fleet may have been created. Check the customer list before trying again.</p>
          <Button className="ghost" onClick={onReload}>
            Close and reload customers
          </Button>
        </Notice>
      ) : null}
      <div className="form-actions">
        <Button type="submit" disabled={mutation.pending || lost}>
          {mutation.pending ? "Creating fleet…" : "Create fleet"}
        </Button>
      </div>
    </form>
  );
}

function Onboarded({
  owner,
  fleet,
  onDone,
}: {
  owner: UserOut;
  fleet: FleetOut;
  onDone: () => void;
}) {
  return (
    <>
      <Notice>
        <p>
          <strong>{fleet.name}</strong> is set up with {owner.name ?? "its owner"} as owner.
        </p>
      </Notice>
      <DetailList
        items={[
          { label: "Fleet", value: fleet.name },
          { label: "Business type", value: fleetKindLabel(fleet.kind) },
          { label: "Owner", value: owner.name ?? "Unnamed owner" },
          { label: "Owner's mobile", value: owner.phone },
          { label: "Owner's email", value: owner.email },
          { label: "Account reference", value: fleet.id },
        ]}
      />
      <p className="muted">
        The owner signs in to Rada with a one-time code sent to{" "}
        {owner.email ?? "their email address"}. Next, stock and commission their tracker under
        Trackers.
      </p>
      <div className="form-actions">
        <Button onClick={onDone}>Done</Button>
      </div>
    </>
  );
}
