"use client";

import { can } from "@rada/access";
import { ApiError } from "@rada/api-client";
import type { Me, PasswordLinkSentOut, UserOut } from "@rada/contracts";
import type { StaffRole } from "@rada/identity";
import { Button, Notice } from "@rada/ui-web";
import { ErrorNotice, Modal, useMutation } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { OfficeStepUp } from "./email-step-up";

const ROLES: readonly StaffRole[] = ["super", "ops", "finance", "support"];
const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";
const needsStepUp = (error: unknown) =>
  error instanceof ApiError && error.code === "step_up_required";

function Guarded({
  services,
  label,
  warning,
  danger = false,
  disabled = false,
  run,
  onDone,
}: {
  services: OfficeServices;
  label: string;
  warning: string;
  danger?: boolean;
  disabled?: boolean;
  run: () => Promise<unknown>;
  onDone: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const mutation = useMutation(useCallback(() => run(), [run]));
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

  if (!confirming) {
    return (
      <Button
        className={danger ? "danger compact" : "compact"}
        disabled={disabled}
        onClick={() => setConfirming(true)}
      >
        {label}
      </Button>
    );
  }
  if (needsStepUp(mutation.error)) {
    return <OfficeStepUp services={services} onVerified={() => void apply()} onCancel={cancel} />;
  }

  return (
    <>
      <Notice tone="warning">{warning} This needs a fresh email code check and is audited.</Notice>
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
          className={danger ? "danger" : ""}
          disabled={mutation.pending}
          onClick={() => void apply()}
        >
          {mutation.pending ? "Saving…" : `Confirm: ${label.toLowerCase()}`}
        </Button>
      </div>
    </>
  );
}

const untilFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function PasswordLinkButton({
  services,
  staff,
}: {
  services: OfficeServices;
  staff: UserOut;
}) {
  const [sent, setSent] = useState<PasswordLinkSentOut | null>(null);
  const mutation = useMutation(
    useCallback(() => services.userCommands.sendStaffPasswordLink(staff.id), [services, staff.id]),
  );
  const send = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      setSent(result.value);
    }
  };

  if (needsStepUp(mutation.error)) {
    return (
      <OfficeStepUp
        services={services}
        onVerified={() => void send()}
        onCancel={() => mutation.reset()}
      />
    );
  }

  return (
    <>
      {sent ? (
        <Notice tone="info">
          Sent to {sent.sent_to}. Valid until {untilFormat.format(new Date(sent.expires_at))}.
        </Notice>
      ) : (
        <Notice tone="warning">{staff.name ?? "This person"} has no password yet.</Notice>
      )}
      {mutation.error ? (
        <ErrorNotice
          error={mutation.error}
          retry={uncertain(mutation.error) ? () => void send() : undefined}
        />
      ) : null}
      <Button className="compact" disabled={mutation.pending} onClick={() => void send()}>
        {mutation.pending ? "Sending…" : sent ? "Send a new link" : "Email a password link"}
      </Button>
    </>
  );
}

export function StaffActions({
  staff,
  services,
  actor,
  onDone,
}: {
  staff: UserOut;
  services: OfficeServices;
  actor: Me;
  onDone: () => void;
}) {
  const [role, setRole] = useState<StaffRole>((staff.role as StaffRole | null) ?? "support");
  const [phone, setPhone] = useState("");
  const disabled = staff.status === "disabled";
  const commands = services.userCommands;

  if (!can(actor, "staff_manage")) {
    return null;
  }

  return (
    <div className="panel-section">
      <h3>Manage account</h3>
      {!staff.has_password && !disabled ? (
        <PasswordLinkButton services={services} staff={staff} />
      ) : null}
      <label>
        Role
        <select value={role} onChange={(event) => setRole(event.target.value as StaffRole)}>
          {ROLES.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
      </label>
      <Guarded
        key={`role-${role}`}
        services={services}
        label="Change role"
        warning={`${staff.name ?? "This person"} becomes ${role}. Their 72-hour trust period restarts.`}
        disabled={role === staff.role}
        run={() => commands.setStaffRole(staff.id, role)}
        onDone={onDone}
      />
      {staff.kinds.includes("owner_user") ? (
        <Notice tone="info">
          {staff.name ?? "This person"} can also sign in to the owner app with this email.
        </Notice>
      ) : can(actor, "customers_edit") ? (
        <>
          {!staff.phone && !disabled ? (
            <p className="muted">
              Set an alert phone first: owner app access needs a phone on the account.
            </p>
          ) : null}
          <Guarded
            services={services}
            label="Give owner app access"
            warning={`${staff.name ?? "This person"} can also sign in to the owner app with this email. It needs a phone on the account (set the alert phone first), and they see a fleet only once they are added to it.`}
            disabled={disabled || !staff.phone}
            run={() => commands.grantOwnerAccess(staff.id)}
            onDone={onDone}
          />
        </>
      ) : null}
      <label>
        Alert phone
        <input
          type="tel"
          inputMode="tel"
          autoComplete="off"
          maxLength={20}
          placeholder="+254712345678"
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
        />
      </label>
      <Guarded
        key={`phone-${phone}`}
        services={services}
        label="Set alert phone"
        warning={`Security alerts for ${staff.name ?? "this person"} are texted to this number. Replacing one restarts their 72-hour trust period.`}
        disabled={!phone.trim()}
        run={() => commands.setStaffAlertPhone(staff.id, phone)}
        onDone={onDone}
      />
      <Guarded
        services={services}
        label={disabled ? "Re-enable account" : "Disable account"}
        danger={!disabled}
        warning={
          disabled
            ? `${staff.name ?? "This person"} can sign in again with their password and an emailed code.`
            : `${staff.name ?? "This person"} is signed out everywhere and cannot sign in until re-enabled.`
        }
        run={() => commands.setStatus(staff.id, disabled ? "active" : "disabled")}
        onDone={onDone}
      />
    </div>
  );
}

export function AddStaff({
  services,
  onClose,
  onAdded,
}: {
  services: OfficeServices;
  onClose: () => void;
  onAdded: () => void;
}) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<StaffRole>("support");
  const [invalid, setInvalid] = useState(false);
  const [created, setCreated] = useState<UserOut | null>(null);
  const mutation = useMutation(
    useCallback(
      () => services.userCommands.createStaff({ name, phone: phone || null, email, role }),
      [services, name, phone, email, role],
    ),
  );
  const create = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      setCreated(result.value);
      onAdded();
    }
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!name.trim() || !email.trim()) {
      setInvalid(true);

      return;
    }
    await create();
  };

  if (created) {
    return (
      <Modal title="Staff account created" onClose={onClose}>
        <PasswordLinkButton services={services} staff={created} />
        <div className="form-actions">
          <Button onClick={onClose}>Done</Button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal title="Add staff" onClose={onClose} closeDisabled={mutation.pending}>
      {needsStepUp(mutation.error) ? (
        <OfficeStepUp
          services={services}
          onVerified={() => void create()}
          onCancel={() => mutation.reset()}
        />
      ) : (
        <form noValidate onSubmit={(event) => void submit(event)}>
          <fieldset disabled={mutation.pending}>
            <label>
              Full name
              <input
                required
                maxLength={80}
                value={name}
                onChange={(event) => {
                  setName(event.target.value);
                  setInvalid(false);
                }}
              />
            </label>
            <label>
              Email
              <input
                required
                type="email"
                maxLength={254}
                value={email}
                onChange={(event) => {
                  setEmail(event.target.value);
                  setInvalid(false);
                }}
              />
            </label>
            <label>
              Alert phone (optional)
              <input
                type="tel"
                maxLength={20}
                placeholder="+254712345678"
                value={phone}
                onChange={(event) => setPhone(event.target.value)}
              />
            </label>
            <label>
              Role
              <select value={role} onChange={(event) => setRole(event.target.value as StaffRole)}>
                {ROLES.map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
          </fieldset>
          {invalid ? <Notice tone="error">Enter a name and an email address.</Notice> : null}
          {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.pending}>
              {mutation.pending ? "Adding…" : "Add staff"}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}
