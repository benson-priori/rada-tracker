"use client";

import { InviteInSchema, type InviteOut, type MemberOut } from "@rada/contracts";
import { seesNoVehicle } from "@rada/tenancy";
import { Button, Notice } from "@rada/ui-web";
import { ErrorNotice, Modal, useMutation } from "@rada/ui-web/client";
import { type FormEvent, type ReactNode, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { SmsStepUp, stepUpRequired, textingCode } from "./sms-step-up";

const ROLES = [
  {
    value: "manager",
    label: "Manager",
    note: "Runs the fleet day to day: vehicles, zones, payments and tracker commands.",
  },
  {
    value: "viewer",
    label: "Viewer",
    note: "Sees vehicles, trips and payments, and can export. Changes nothing.",
  },
  { value: "member", label: "Member", note: "Like a viewer, and can also manage alerts." },
] as const;

type Role = (typeof ROLES)[number]["value"];

const roleNote = (role: Role) => ROLES.find((entry) => entry.value === role)?.note ?? "";

/** `0712 345 678`, `254712345678` and `+254712345678` all become `+254712345678`. */
export function toE164(raw: string): string {
  const digits = raw.replace(/[\s()-]/g, "");
  if (digits.startsWith("+")) {
    return digits;
  }
  if (/^0\d{9}$/.test(digits)) {
    return `+254${digits.slice(1)}`;
  }

  return `+${digits}`;
}

/** Blank means every vehicle (null); otherwise plates split on commas, spaces or lines. */
export function toScope(raw: string): string[] | null {
  const plates = raw
    .split(/[\s,]+/)
    .map((plate) => plate.trim().toUpperCase())
    .filter(Boolean);

  return plates.length ? [...new Set(plates)] : null;
}

function RoleSelect({ value, onChange }: { value: Role; onChange: (role: Role) => void }) {
  return (
    <label>
      Role
      <select value={value} onChange={(event) => onChange(event.target.value as Role)}>
        {ROLES.map((entry) => (
          <option key={entry.value} value={entry.value}>
            {entry.label}
          </option>
        ))}
      </select>
      <small>{roleNote(value)}</small>
    </label>
  );
}

/** Every team change is confirmed, and the API may ask for an emailed code first. */
function ActionModal({
  services,
  title,
  confirmLabel,
  busyLabel,
  perform,
  onDone,
  onClose,
  canSubmit = true,
  children,
}: {
  services: OwnerServices;
  title: string;
  confirmLabel: string;
  busyLabel: string;
  perform: () => Promise<unknown>;
  onDone: () => void;
  onClose: () => void;
  canSubmit?: boolean;
  children: ReactNode;
}) {
  const mutation = useMutation(
    useMemo(() => textingCode(services, (action: () => Promise<unknown>) => action()), [services]),
  );
  const run = async () => {
    const result = await mutation.run(perform);
    if (result.ok) {
      onDone();
    }
  };
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (canSubmit) {
      void run();
    }
  };
  const cancel = () => {
    mutation.reset();
    onClose();
  };

  return (
    <Modal title={title} onClose={cancel} closeDisabled={mutation.pending}>
      {stepUpRequired(mutation.error) ? (
        <SmsStepUp services={services} onVerified={() => void run()} onCancel={cancel} />
      ) : (
        <form noValidate onSubmit={submit}>
          {children}
          {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={cancel}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.pending || !canSubmit}>
              {mutation.pending ? busyLabel : confirmLabel}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}

export function InviteMember({
  services,
  onDone,
  onClose,
}: {
  services: OwnerServices;
  onDone: () => void;
  onClose: () => void;
}) {
  const [phone, setPhone] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [plates, setPlates] = useState("");
  const scope = toScope(plates);
  const parsed = InviteInSchema.safeParse({
    phone: toE164(phone),
    role,
    vehicle_scope: scope,
  });

  return (
    <ActionModal
      services={services}
      title="Invite a team member"
      confirmLabel="Send invitation"
      busyLabel="Sending…"
      canSubmit={parsed.success}
      perform={() => services.members.invite(toE164(phone), role, scope)}
      onDone={onDone}
      onClose={onClose}
    >
      <label>
        Phone number (like 0712 345 678)
        <input
          required
          type="tel"
          autoComplete="off"
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
        />
      </label>
      <RoleSelect value={role} onChange={setRole} />
      <label>
        Vehicles (optional)
        <input
          autoCapitalize="characters"
          autoComplete="off"
          placeholder="Blank for all vehicles, or plates like KDM 295M, KDN 100A"
          value={plates}
          onChange={(event) => setPlates(event.target.value)}
        />
      </label>
      <Notice>We text them a link. Access starts only when they accept it.</Notice>
    </ActionModal>
  );
}

export function MemberActions({
  services,
  member,
  onDone,
}: {
  services: OwnerServices;
  member: MemberOut;
  onDone: () => void;
}) {
  const [open, setOpen] = useState<"role" | "remove" | null>(null);
  const [role, setRole] = useState<Role>(
    ROLES.some((entry) => entry.value === member.role) ? (member.role as Role) : "viewer",
  );
  const name = member.name ?? "This person";
  const close = () => setOpen(null);
  const done = () => {
    close();
    onDone();
  };

  if (member.role === "owner") {
    return null;
  }

  return (
    <>
      <div className="form-actions">
        {seesNoVehicle(member) ? (
          <span className="muted">
            {name} sees no vehicle. Tick a vehicle under &quot;Vehicle access by vehicle&quot;
            before changing their role.
          </span>
        ) : (
          <Button className="ghost" onClick={() => setOpen("role")}>
            Change role
          </Button>
        )}
        <Button className="ghost" onClick={() => setOpen("remove")}>
          Remove
        </Button>
      </div>
      {open === "role" ? (
        <ActionModal
          services={services}
          title={`Change role for ${member.name ?? "this person"}`}
          confirmLabel="Change role"
          busyLabel="Saving…"
          canSubmit={role !== member.role}
          perform={() => services.members.setMember(member.user_id, role, member.vehicle_scope)}
          onDone={done}
          onClose={close}
        >
          <RoleSelect value={role} onChange={setRole} />
          <Notice>Their vehicle access stays as it is.</Notice>
        </ActionModal>
      ) : null}
      {open === "remove" ? (
        <ActionModal
          services={services}
          title={`Remove ${member.name ?? "this person"}`}
          confirmLabel="Remove"
          busyLabel="Removing…"
          perform={() => services.members.removeMember(member.user_id)}
          onDone={done}
          onClose={close}
        >
          <Notice tone="warning">
            {name} loses access to this account at once. They can be invited again later.
          </Notice>
        </ActionModal>
      ) : null}
    </>
  );
}

export function RevokeInvite({
  services,
  invite,
  onDone,
}: {
  services: OwnerServices;
  invite: InviteOut;
  onDone: () => void;
}) {
  const [open, setOpen] = useState(false);

  return (
    <>
      <Button className="ghost" onClick={() => setOpen(true)}>
        Revoke
      </Button>
      {open ? (
        <ActionModal
          services={services}
          title="Revoke invitation"
          confirmLabel="Revoke"
          busyLabel="Revoking…"
          perform={() => services.members.revokeInvite(invite.id)}
          onDone={() => {
            setOpen(false);
            onDone();
          }}
          onClose={() => setOpen(false)}
        >
          <Notice tone="warning">
            The invitation to {invite.phone} stops working at once. You can invite them again.
          </Notice>
        </ActionModal>
      ) : null}
    </>
  );
}
