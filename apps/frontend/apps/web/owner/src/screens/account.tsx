"use client";

import { useCallback, useState } from "react";
import type { Me } from "@rada/contracts";
import { Button, Notice, PageTitle, Panel, StatusPill } from "@rada/ui-web";
import { DataTable, ErrorNotice, Modal, useMutation, useResource } from "@rada/ui-web/client";
import { formatDate } from "@rada/format";
import type { OwnerServices } from "../services";
export default function Account({
  services,
  actor
}: {
  services: OwnerServices;
  actor: Me;
}) {
  const resource = useResource(useCallback((signal: AbortSignal) => services.identity.sessions(signal), [services]));
  const [revokeId, setRevokeId] = useState<string | null>(null);
  const mutation = useMutation(useCallback((id: string) => services.identity.revoke(id), [services]));
  const confirm = async () => {
    if (revokeId) {
      const result = await mutation.run(revokeId);
      if (result.ok) {
        setRevokeId(null);
        resource.reload();
      }
    }
  };
  return <>
  <PageTitle eyebrow="ACCOUNT & SECURITY" title="Your account. Your control." description="Review where you are signed in and the access your account holds." />
  <Panel>
    <div className="panel-heading">
      <h2>Account access</h2>
      <StatusPill status={actor.role ?? "No active membership"} />
    </div>
    <div className="panel-body">
      <dl className="detail-list">
        <div>
          <dt>Account type</dt>
          <dd>
            {actor.kind.replaceAll("_", " ")}
          </dd>
        </div>
        <div>
          <dt>Businesses</dt>
          <dd>
            {actor.memberships.length}
          </dd>
        </div>
        <div>
          <dt>Additional verification</dt>
          <dd>
            {actor.stepped_up_until ? `Valid until ${formatDate(actor.stepped_up_until)}` : "Requested when needed"}
          </dd>
        </div>
        <div>
          <dt>Security restriction</dt>
          <dd>
            {actor.cooling_until ? "A cooling period is in effect" : "No cooling period reported"}
          </dd>
        </div>
      </dl>
    </div>
  </Panel>
    <Panel>
    <div className="panel-heading">
      <div>
        <h2>Where you are signed in</h2>
        <span>Remove sessions you no longer recognise</span>
      </div>
      <Button className="ghost" onClick={resource.reload}>Refresh</Button>
    </div>
    {resource.error ? <ErrorNotice error={resource.error} retry={resource.reload} /> : <DataTable rows={resource.data?.items ?? []} rowKey={row => row.session_id} columns={[{
        key: "device",
        label: "Device",
        cell: row => <>
      {row.device_name ?? row.user_agent ?? row.kind}
      {row.current ? <small>This session</small> : null}
    </>
      }, {
        key: "date",
        label: "Last active",
        cell: row => formatDate(row.last_seen)
      }, {
        key: "action",
        label: "Action",
        cell: row => row.current ? <StatusPill status="active" /> : <Button className="ghost compact" onClick={() => setRevokeId(row.session_id)}>Sign out device</Button>
      }]} />}
  </Panel>
  <Notice>Rada will ask you to verify your identity before sensitive account changes.</Notice>
    {revokeId ? <Modal title="Sign this device out?" onClose={() => setRevokeId(null)}>
    <p>That session will lose access to your account. The person using it will need to sign in again.</p>
    {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
    <div className="form-actions">
      <Button className="ghost" onClick={() => setRevokeId(null)}>Cancel</Button>
      <Button className="danger" disabled={mutation.pending} onClick={() => void confirm()}>
        {mutation.pending ? "Signing out…" : "Sign out this device"}
      </Button>
    </div>
  </Modal> : null}
</>;
}
