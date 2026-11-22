"use client";

import { ApiError } from "@rada/api-client";
import { formatDate } from "@rada/format";
import {
  transferIsClosed,
  transferIsOpen,
  type TransferOut,
  transferStatusWords,
} from "@rada/tenancy";
import { Button, DetailList, Notice, Panel, Spinner } from "@rada/ui-web";
import {
  DataTable,
  ErrorNotice,
  Modal,
  StepUpForm,
  useMutation,
  useResource,
} from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";

const stepUpRequired = (error: unknown) =>
  error instanceof ApiError && error.code === "step_up_required";
const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";
const person = (name: string | null, phone: string | null) =>
  [name, phone].filter(Boolean).join(" · ") || "Not available";

/** Office view of a fleet's ownership transfers: confirm or cancel the open one, see the history. */
export function OwnershipTransferPanel({
  tenantId,
  services,
  canEdit,
}: {
  tenantId: string;
  services: OfficeServices;
  canEdit: boolean;
}) {
  const transfers = useResource(
    useCallback(
      (signal: AbortSignal) => services.transfers.staffList(tenantId, signal),
      [services, tenantId],
    ),
  );
  const items = transfers.data?.items ?? [];
  const open = items.find(transferIsOpen) ?? null;
  const history = items.filter(transferIsClosed);

  return (
    <Panel aria-label="Ownership transfer">
      <div className="panel-heading">
        <div>
          <h3>Ownership transfer</h3>
          <span>Confirm a hand-over only after checking identity</span>
        </div>
      </div>
      {transfers.error ? <ErrorNotice error={transfers.error} retry={transfers.reload} /> : null}
      {transfers.loading ? <Spinner label="Loading ownership transfers" /> : null}
      {open ? (
        <OpenTransfer
          transfer={open}
          services={services}
          canEdit={canEdit}
          onDone={() => transfers.reload()}
        />
      ) : transfers.loading ? null : (
        <p className="panel-section">No ownership transfer is under way for this fleet.</p>
      )}
      {history.length ? (
        <div className="panel-section">
          <h4>History</h4>
          <DataTable
            rows={history}
            rowKey={(row) => row.id}
            columns={[
              { key: "to", label: "New owner", cell: (row) => person(row.to_name, row.to_phone) },
              { key: "status", label: "Outcome", cell: (row) => transferStatusWords(row) },
              { key: "started", label: "Started", cell: (row) => formatDate(row.started_at) },
            ]}
          />
        </div>
      ) : null}
    </Panel>
  );
}

function OpenTransfer({
  transfer,
  services,
  canEdit,
  onDone,
}: {
  transfer: TransferOut;
  services: OfficeServices;
  canEdit: boolean;
  onDone: () => void;
}) {
  const [action, setAction] = useState<"confirm" | "cancel" | null>(null);

  return (
    <section className="panel-section" aria-label="Open transfer">
      <DetailList
        items={[
          { label: "From", value: person(transfer.from_name, transfer.from_phone) },
          { label: "To", value: person(transfer.to_name, transfer.to_phone) },
          { label: "Status", value: transferStatusWords(transfer) },
          { label: "Started", value: formatDate(transfer.started_at) },
          { label: "Expires", value: formatDate(transfer.expires_at) },
        ]}
      />
      {canEdit ? (
        <div className="form-actions">
          <Button className="ghost" onClick={() => setAction("cancel")}>
            Cancel transfer
          </Button>
          <Button onClick={() => setAction("confirm")}>Confirm new owner</Button>
        </div>
      ) : null}
      {action === "confirm" ? (
        <ConfirmNewOwner
          transfer={transfer}
          services={services}
          onClose={() => setAction(null)}
          onDone={onDone}
        />
      ) : null}
      {action === "cancel" ? (
        <CancelTransfer
          transfer={transfer}
          services={services}
          onClose={() => setAction(null)}
          onDone={onDone}
        />
      ) : null}
    </section>
  );
}

function ConfirmNewOwner({
  transfer,
  services,
  onClose,
  onDone,
}: {
  transfer: TransferOut;
  services: OfficeServices;
  onClose: () => void;
  onDone: () => void;
}) {
  const mutation = useMutation(
    useCallback(() => services.transfers.staffConfirm(transfer.id), [services, transfer.id]),
  );
  const confirm = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onClose();
      onDone();
    }
  };

  return (
    <Modal title="Confirm new owner" onClose={onClose} closeDisabled={mutation.pending}>
      {stepUpRequired(mutation.error) ? (
        <StepUpForm
          verify={(code) => services.identity.stepUp("totp", code)}
          onVerified={() => void confirm()}
          onCancel={onClose}
        />
      ) : (
        <>
          <Notice tone="warning">
            Call both numbers. Check the new owner&apos;s ID and the vehicle logbooks before
            confirming. This needs a fresh authenticator check and is written to the audit log.
          </Notice>
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onDone : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={onClose}>
              Cancel
            </Button>
            <Button disabled={mutation.pending} onClick={() => void confirm()}>
              {mutation.pending ? "Confirming…" : "Confirm new owner"}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}

function CancelTransfer({
  transfer,
  services,
  onClose,
  onDone,
}: {
  transfer: TransferOut;
  services: OfficeServices;
  onClose: () => void;
  onDone: () => void;
}) {
  const mutation = useMutation(
    useCallback(() => services.transfers.staffCancel(transfer.id), [services, transfer.id]),
  );
  const cancel = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onClose();
      onDone();
    }
  };

  return (
    <Modal title="Cancel this transfer?" onClose={onClose} closeDisabled={mutation.pending}>
      {stepUpRequired(mutation.error) ? (
        <StepUpForm
          verify={(code) => services.identity.stepUp("totp", code)}
          onVerified={() => void cancel()}
          onCancel={onClose}
        />
      ) : (
        <>
          <Notice tone="warning">
            The hand-over stops and the fleet stays with its current owner. This is written to the
            audit log.
          </Notice>
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onDone : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={onClose}>
              Keep the transfer
            </Button>
            <Button className="danger" disabled={mutation.pending} onClick={() => void cancel()}>
              {mutation.pending ? "Cancelling…" : "Cancel transfer"}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}
