"use client";

import { normaliseKenyanPhone } from "@rada/contracts";
import { formatDate } from "@rada/format";
import {
  transferIsOpen,
  type TransferOut,
  type TransferStartedOut,
  transferStatusWords,
} from "@rada/tenancy";
import { Button, EmptyState, Notice, PageTitle, Panel, scopedPath, Spinner } from "@rada/ui-web";
import { ErrorNotice, Modal, useMutation, useResource } from "@rada/ui-web/client";
import Link from "next/link";
import { type FormEvent, useCallback, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { SmsStepUp, stepUpRequired, textingCode } from "./sms-step-up";

const recipient = (transfer: TransferOut) =>
  transfer.to_name ?? transfer.to_phone ?? "the new owner";

/** The owner's view of handing their fleet on: one open transfer at a time, else a way to start one. */
export function OwnershipPanel({ services }: { services: OwnerServices }) {
  const transfers = useResource(
    useCallback((signal: AbortSignal) => services.transfers.list(signal), [services]),
  );
  const [starting, setStarting] = useState(false);
  const [sms, setSms] = useState<TransferStartedOut["sms"] | null>(null);
  const open = transfers.data?.items.find(transferIsOpen) ?? null;

  return (
    <Panel aria-label="Ownership">
      <div className="panel-heading">
        <div>
          <h2>Ownership</h2>
          <span>Hand this fleet to a new owner</span>
        </div>
      </div>
      <div className="panel-body">
        {sms === "sent" ? <Notice>We have texted the new owner to accept.</Notice> : null}
        {sms !== null && sms !== "sent" && sms !== "pending" ? (
          <Notice tone="warning">
            We couldn&apos;t text them. Ask them to sign in at radatrack.veripay.ke to accept.
          </Notice>
        ) : null}
        {sms === "pending" ? <Notice>The text to the new owner is on its way.</Notice> : null}
        {transfers.loading ? (
          <Spinner label="Loading ownership transfers" />
        ) : transfers.error ? (
          <ErrorNotice error={transfers.error} retry={transfers.reload} />
        ) : open ? (
          <OpenTransfer services={services} transfer={open} onChanged={() => transfers.reload()} />
        ) : (
          <>
            <p>
              The new owner gets full control of this fleet and you become a manager. Start the
              hand-over below.
            </p>
            <div className="form-actions">
              <Button onClick={() => setStarting(true)}>Hand this fleet to a new owner</Button>
            </div>
          </>
        )}
      </div>
      {starting ? (
        <StartTransfer
          services={services}
          onClose={() => setStarting(false)}
          onStarted={(started) => {
            setStarting(false);
            setSms(started.sms);
            transfers.reload();
          }}
        />
      ) : null}
    </Panel>
  );
}

function StartTransfer({
  services,
  onStarted,
  onClose,
}: {
  services: OwnerServices;
  onStarted: (started: TransferStartedOut) => void;
  onClose: () => void;
}) {
  const [phone, setPhone] = useState("");
  const [tried, setTried] = useState(false);
  const mutation = useMutation(
    useMemo(
      () => textingCode(services, (value: string) => services.transfers.start(value)),
      [services],
    ),
  );
  const normalised = normaliseKenyanPhone(phone.trim());
  const run = async () => {
    if (!normalised) {
      return;
    }
    const result = await mutation.run(normalised);
    if (result.ok) {
      onStarted(result.value);
    }
  };
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    void run();
  };

  return (
    <Modal
      title="Hand this fleet to a new owner"
      onClose={onClose}
      closeDisabled={mutation.pending}
    >
      {stepUpRequired(mutation.error) ? (
        <SmsStepUp services={services} onVerified={() => void run()} onCancel={onClose} />
      ) : (
        <form className="stack" noValidate onSubmit={submit}>
          <Notice tone="warning">
            The new owner gets full control and you become a manager. The Rada office will call both
            of you to confirm before it happens.
          </Notice>
          <label>
            New owner&apos;s phone number
            <small>A Kenyan mobile number, like 0712 345 678.</small>
            <input
              type="tel"
              autoComplete="tel"
              maxLength={20}
              value={phone}
              aria-invalid={tried && !normalised}
              onChange={(event) => setPhone(event.target.value)}
            />
          </label>
          {tried && !normalised ? (
            <Notice tone="error">Enter a Kenyan mobile number, like 0712 345 678.</Notice>
          ) : null}
          {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
          <Notice>You may first be asked for a code we email to you.</Notice>
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.pending}>
              {mutation.pending ? "Starting…" : "Start hand-over"}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}

function OpenTransfer({
  services,
  transfer,
  onChanged,
}: {
  services: OwnerServices;
  transfer: TransferOut;
  onChanged: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const mutation = useMutation(
    useCallback(() => services.transfers.cancel(transfer.id), [services, transfer.id]),
  );
  const cancelNow = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      setConfirming(false);
      onChanged();
    }
  };

  return (
    <>
      <dl className="detail-list">
        <div>
          <dt>Handing to</dt>
          <dd>{recipient(transfer)}</dd>
        </div>
        <div>
          <dt>Status</dt>
          <dd>{transferStatusWords(transfer)}</dd>
        </div>
        <div>
          <dt>Expires</dt>
          <dd>{formatDate(transfer.expires_at)}</dd>
        </div>
      </dl>
      <div className="form-actions">
        <Button className="ghost" onClick={() => setConfirming(true)}>
          Cancel hand-over
        </Button>
      </div>
      {confirming ? (
        <Modal
          title="Cancel this hand-over?"
          onClose={() => setConfirming(false)}
          closeDisabled={mutation.pending}
        >
          <p>
            The hand-over to {recipient(transfer)} stops and this fleet stays yours. You can start
            another later.
          </p>
          {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
          <div className="form-actions">
            <Button
              className="ghost"
              disabled={mutation.pending}
              onClick={() => setConfirming(false)}
            >
              Keep the hand-over
            </Button>
            <Button className="danger" disabled={mutation.pending} onClick={() => void cancelNow()}>
              {mutation.pending ? "Cancelling…" : "Cancel hand-over"}
            </Button>
          </div>
        </Modal>
      ) : null}
    </>
  );
}

/** The target page: fleets other owners are handing to this signed-in user. Reachable with no fleet of one's own. */
export default function OwnershipTransfersPage({ services }: { services: OwnerServices }) {
  const transfers = useResource(
    useCallback((signal: AbortSignal) => services.transfers.myList(signal), [services]),
  );
  const incoming = transfers.data?.items ?? [];

  return (
    <>
      <PageTitle
        eyebrow="OWNERSHIP"
        title="A fleet handed to you."
        description="Accept to take over a fleet an owner is handing to you."
      />
      {transfers.loading ? (
        <Spinner label="Loading ownership transfers" />
      ) : transfers.error ? (
        <ErrorNotice error={transfers.error} retry={transfers.reload} />
      ) : incoming.length ? (
        incoming.map((transfer) => (
          <IncomingTransfer
            key={transfer.id}
            services={services}
            transfer={transfer}
            onChanged={() => transfers.reload()}
          />
        ))
      ) : (
        <EmptyState
          title="No fleet is being handed to you"
          detail="When an owner starts handing you a fleet, it appears here to accept."
          action={
            <Link className="rada-button" href="/dashboard">
              Open overview
            </Link>
          }
        />
      )}
    </>
  );
}

function IncomingTransfer({
  services,
  transfer,
  onChanged,
}: {
  services: OwnerServices;
  transfer: TransferOut;
  onChanged: () => void;
}) {
  const [accepted, setAccepted] = useState<TransferOut | null>(null);
  const accept = useMutation(
    useMemo(
      () => textingCode(services, () => services.transfers.accept(transfer.id)),
      [services, transfer.id],
    ),
  );
  const decline = useMutation(
    useCallback(() => services.transfers.decline(transfer.id), [services, transfer.id]),
  );
  const from = transfer.from_name ?? transfer.from_phone ?? "An owner";
  const runAccept = async () => {
    const result = await accept.run(undefined);
    if (result.ok) {
      setAccepted(result.value);
      onChanged();
    }
  };
  const runDecline = async () => {
    const result = await decline.run(undefined);
    if (result.ok) {
      onChanged();
    }
  };

  if (accepted) {
    const done = accepted.status === "completed";

    return (
      <Panel>
        <div className="panel-body">
          <Notice>
            {done
              ? "The fleet is now yours."
              : "Accepted. The fleet becomes yours once the Rada office confirms."}
          </Notice>
          {done ? (
            <Link className="rada-button" href={scopedPath("/dashboard", accepted.tenant_id)}>
              Open the fleet
            </Link>
          ) : null}
        </div>
      </Panel>
    );
  }

  return (
    <Panel>
      <div className="panel-body">
        <p>
          <strong>{from}</strong> wants to hand you the fleet <strong>{transfer.fleet_name}</strong>
          .
        </p>
        {stepUpRequired(accept.error) ? (
          <SmsStepUp
            services={services}
            onVerified={() => void runAccept()}
            onCancel={() => accept.reset()}
          />
        ) : (
          <>
            {accept.error ? <ErrorNotice error={accept.error} /> : null}
            {decline.error ? <ErrorNotice error={decline.error} /> : null}
            <Notice>Accepting may first ask for a code we email to you.</Notice>
            <div className="form-actions">
              <Button
                className="ghost"
                disabled={accept.pending || decline.pending}
                onClick={() => void runDecline()}
              >
                {decline.pending ? "Declining…" : "Decline"}
              </Button>
              <Button disabled={accept.pending || decline.pending} onClick={() => void runAccept()}>
                {accept.pending ? "Accepting…" : "Accept the fleet"}
              </Button>
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}
