"use client";

import type { Me, ProfileOut, SessionOut, SessionsOut } from "@rada/contracts";
import { accountKindLabel, formatDate } from "@rada/format";
import { type ReactNode, useState } from "react";

import { useSessionControl } from "./account-control";
import { DataTable, ErrorNotice, Modal } from "./data";
import { useResource } from "./hooks";
import {
  Button,
  DetailList,
  EmptyState,
  Notice,
  PageTitle,
  Panel,
  Spinner,
  StatusPill,
} from "./index";

interface AccountProps {
  actor: Me;
  loadProfile: (signal: AbortSignal) => Promise<ProfileOut>;
  loadSessions: (signal: AbortSignal) => Promise<SessionsOut>;
  revokeSession: (id: string) => Promise<void>;
  /** Renders a phone change below the details; it reports the changed profile, which the details then show. */
  phoneChange?: ((onChanged: (profile: ProfileOut) => void) => ReactNode) | undefined;
}

function SessionAction({
  row,
  disabled,
  select,
}: {
  row: SessionOut;
  disabled: boolean;
  select: (row: SessionOut) => void;
}) {
  const open = () => select(row);

  return row.current ? (
    <span>This session</span>
  ) : (
    <Button className="ghost compact" disabled={disabled} onClick={open}>
      Sign out {row.device_name ?? row.user_agent ?? row.kind}
    </Button>
  );
}

export function AccountView({
  actor,
  loadProfile,
  loadSessions,
  revokeSession,
  phoneChange,
}: AccountProps) {
  const profile = useResource(loadProfile);
  const [changed, setChanged] = useState<ProfileOut | null>(null);
  const details = changed ?? profile.data;
  const reloadProfile = () => {
    setChanged(null);
    profile.reload();
  };
  const flow = useSessionControl(loadSessions, revokeSession);

  return (
    <>
      <PageTitle
        eyebrow="ACCOUNT & SECURITY"
        title="Your account. Your control."
        description="Review your identity, business access and the devices signed in to your account."
      />
      <Panel>
        <div className="panel-heading">
          <h2>Your details</h2>
          <Button className="ghost" onClick={reloadProfile}>
            Reload profile
          </Button>
        </div>
        <div className="panel-body">
          {profile.loading ? (
            <Spinner label="Loading profile" />
          ) : profile.error ? (
            <ErrorNotice error={profile.error} retry={reloadProfile} />
          ) : details ? (
            <DetailList
              items={[
                { label: "Name", value: details.name },
                { label: "Phone", value: details.phone },
                { label: "Email", value: details.email },
                { label: "Account type", value: accountKindLabel(details.kind) },
                { label: "Member since", value: formatDate(details.created_at) },
                {
                  label: "Password",
                  value: details.has_password ? "Configured" : "Not configured",
                },
                {
                  label: "Authenticator",
                  value: details.has_totp ? "Configured" : "Not configured",
                },
                {
                  label: "Cooling period",
                  value: details.cooling_until
                    ? `Until ${formatDate(details.cooling_until)}`
                    : "None reported",
                },
              ]}
            />
          ) : null}
        </div>
      </Panel>
      {phoneChange?.(setChanged)}
      <Panel>
        <div className="panel-heading">
          <h2>Account access</h2>
          <StatusPill status={actor.role ?? actor.kind} />
        </div>
        <div className="panel-body">
          <DetailList
            items={[
              { label: "Businesses", value: actor.memberships.length },
              { label: "Active business", value: actor.tenant_id ?? "No business selected" },
              {
                label: "Additional verification",
                value: actor.stepped_up_until
                  ? `Valid until ${formatDate(actor.stepped_up_until)}`
                  : "Requested when needed",
              },
              {
                label: "Security restriction",
                value: actor.cooling_until
                  ? `Cooling period until ${formatDate(actor.cooling_until)}`
                  : "No cooling period reported",
              },
            ]}
          />
        </div>
      </Panel>
      <Panel>
        <div className="panel-heading">
          <div>
            <h2>Where you are signed in</h2>
            <span>Remove devices you no longer recognise</span>
          </div>
          <Button
            className="ghost"
            disabled={flow.mutation.pending || flow.sessions.loading}
            onClick={flow.refresh}
          >
            Refresh sessions
          </Button>
        </div>
        {flow.message ? <Notice>{flow.message}</Notice> : null}
        {flow.mutation.error ? <ErrorNotice error={flow.mutation.error} /> : null}
        {flow.sessions.loading ? (
          <Spinner label="Loading sessions" />
        ) : flow.sessions.error ? (
          <ErrorNotice error={flow.sessions.error} retry={flow.refresh} />
        ) : flow.sessions.data?.items.length ? (
          <DataTable
            rows={flow.sessions.data.items}
            rowKey={sessionKey}
            columns={[
              {
                key: "device",
                label: "Device",
                cell: (row) => (
                  <>
                    {row.device_name ?? row.user_agent ?? row.kind}
                    <small>{row.kind}</small>
                  </>
                ),
              },
              { key: "last", label: "Last active", cell: (row) => formatDate(row.last_seen) },
              { key: "created", label: "Signed in", cell: (row) => formatDate(row.created_at) },
              {
                key: "trusted",
                label: "Trusted until",
                cell: (row) => (row.trusted_until ? formatDate(row.trusted_until) : "Not trusted"),
              },
              {
                key: "action",
                label: "Action",
                cell: (row) => (
                  <SessionAction
                    row={row}
                    disabled={flow.blocked || flow.mutation.pending}
                    select={flow.select}
                  />
                ),
              },
            ]}
          />
        ) : (
          <EmptyState
            title="No sessions returned"
            detail="Refresh to check your current sign-ins. This does not sign you out."
          />
        )}
      </Panel>
      {flow.selected ? (
        <Modal
          title="Sign this device out?"
          onClose={flow.close}
          closeDisabled={flow.mutation.pending}
        >
          <p>
            <strong>
              {flow.selected.device_name ?? flow.selected.user_agent ?? flow.selected.kind}
            </strong>{" "}
            will lose access to your account and must sign in again. Your current session stays
            signed in.
          </p>
          <div className="form-actions">
            <Button className="ghost" disabled={flow.mutation.pending} onClick={flow.close}>
              Cancel
            </Button>
            <Button className="danger" disabled={flow.mutation.pending} onClick={flow.confirm}>
              {flow.mutation.pending ? "Signing out…" : "Sign out this device"}
            </Button>
          </div>
        </Modal>
      ) : null}
    </>
  );
}

const sessionKey = (row: SessionOut) => row.session_id;
