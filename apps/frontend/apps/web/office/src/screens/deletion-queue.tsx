"use client";

import { ApiError } from "@rada/api-client";
import type { DeletionCursor, DeletionQueueItem } from "@rada/contracts";
import { accountKindLabel, formatDate } from "@rada/format";
import { Button, Notice, Panel, Spinner } from "@rada/ui-web";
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

const REASON_MAX = 200;
const stepUpRequired = (error: unknown) =>
  error instanceof ApiError && error.code === "step_up_required";
const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";
const who = (row: DeletionQueueItem) => row.name ?? row.phone ?? row.email ?? "This person";
const refusals: Record<string, string> = {
  sole_owner:
    "They own a customer account that still has other members. Transfer the ownership or remove the members first, then complete the request.",
  deletion_request_state: "This request was already completed or declined.",
  deletion_request_not_found: "This request no longer exists.",
};
const refusal = (error: unknown) =>
  error instanceof ApiError ? (refusals[error.code] ?? null) : null;

type Decision = "complete" | "decline";

/** Account deletion requests: the office erases the person within the due date, or declines with a reason. */
export function DeletionQueuePanel({
  services,
  canDecide,
}: {
  services: OfficeServices;
  canDecide: boolean;
}) {
  const first = useResource(
    useCallback((signal: AbortSignal) => services.deletions.list(null, signal), [services]),
  );
  const [more, setMore] = useState<{ items: DeletionQueueItem[]; next: DeletionCursor | null }>({
    items: [],
    next: null,
  });
  const [moreError, setMoreError] = useState<unknown>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [chosen, setChosen] = useState<{ row: DeletionQueueItem; decision: Decision } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const items = [...(first.data?.items ?? []), ...more.items];
  const next = more.items.length ? more.next : (first.data?.next ?? null);
  const reload = () => {
    setMore({ items: [], next: null });
    setMoreError(null);
    first.reload();
  };
  const showMore = async () => {
    if (!next) {
      return;
    }
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await services.deletions.list(next);
      setMore((current) => ({ items: [...current.items, ...page.items], next: page.next }));
    } catch (error) {
      setMoreError(error);
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <Panel aria-label="Account deletion requests">
      <div className="panel-heading">
        <div>
          <h3>Account deletion requests</h3>
          <span>People who asked to delete their account, oldest first</span>
        </div>
      </div>
      {done ? <Notice tone="info">{done}</Notice> : null}
      {first.error ? <ErrorNotice error={first.error} retry={reload} /> : null}
      {first.loading ? <Spinner label="Loading account deletion requests" /> : null}
      {!first.loading && !first.error && items.length === 0 ? (
        <p className="panel-section">Nobody is waiting for their account to be deleted.</p>
      ) : null}
      {items.length ? (
        <div className="panel-section">
          <DataTable
            rows={items}
            rowKey={(row) => row.id}
            columns={[
              {
                key: "person",
                label: "Person",
                cell: (row) => (
                  <>
                    <strong>{row.name ?? "No name on file"}</strong>
                    <br />
                    {row.phone ?? row.email ?? "No contact on file"}
                  </>
                ),
              },
              { key: "kind", label: "Account", cell: (row) => accountKindLabel(row.kind) },
              { key: "asked", label: "Asked on", cell: (row) => formatDate(row.requested_at) },
              { key: "due", label: "Due by", cell: (row) => formatDate(row.due_by) },
              { key: "reason", label: "Their reason", cell: (row) => row.reason ?? "None given" },
              ...(canDecide
                ? [
                    {
                      key: "decide",
                      label: "Action",
                      cell: (row: DeletionQueueItem) => (
                        <div className="form-actions">
                          <Button
                            aria-label={`Delete the account of ${who(row)}`}
                            onClick={() => {
                              setDone(null);
                              setChosen({ row, decision: "complete" });
                            }}
                          >
                            Delete account
                          </Button>
                          <Button
                            className="ghost"
                            aria-label={`Decline the deletion request of ${who(row)}`}
                            onClick={() => {
                              setDone(null);
                              setChosen({ row, decision: "decline" });
                            }}
                          >
                            Decline
                          </Button>
                        </div>
                      ),
                    },
                  ]
                : []),
            ]}
          />
          {moreError ? <ErrorNotice error={moreError} retry={() => void showMore()} /> : null}
          {next ? (
            <Button className="ghost" disabled={loadingMore} onClick={() => void showMore()}>
              {loadingMore ? "Loading…" : "Show more"}
            </Button>
          ) : null}
        </div>
      ) : null}
      {chosen ? (
        <DecideDeletion
          row={chosen.row}
          decision={chosen.decision}
          services={services}
          onClose={() => setChosen(null)}
          onDone={(text) => {
            setChosen(null);
            setDone(text);
            reload();
          }}
          onUncertain={reload}
        />
      ) : null}
    </Panel>
  );
}

function DecideDeletion({
  row,
  decision,
  services,
  onClose,
  onDone,
  onUncertain,
}: {
  row: DeletionQueueItem;
  decision: Decision;
  services: OfficeServices;
  onClose: () => void;
  onDone: (text: string) => void;
  onUncertain: () => void;
}) {
  const [reason, setReason] = useState("");
  const completing = decision === "complete";
  const name = who(row);
  const mutation = useMutation(
    useCallback(async () => {
      if (completing) {
        await services.deletions.complete(row.id);

        return `${name}'s account is deleted. Their details are erased and they are signed out.`;
      }
      await services.deletions.decline(row.id, reason);

      return `${name}'s deletion request is declined. Their account is kept.`;
    }, [services, completing, row.id, name, reason]),
  );
  const decide = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onDone(result.value);
    }
  };
  const blank = !completing && reason.trim().length === 0;
  const plain = refusal(mutation.error);

  return (
    <Modal
      title={completing ? "Delete this account?" : "Decline this request?"}
      onClose={onClose}
      closeDisabled={mutation.pending}
    >
      {stepUpRequired(mutation.error) ? (
        <StepUpForm
          verify={(code) => services.identity.stepUp("totp", code)}
          onVerified={() => void decide()}
          onCancel={onClose}
        />
      ) : (
        <>
          <Notice tone="warning">
            {completing
              ? `${name}'s name, phone and email are erased, the account is disabled, every session is signed out and their phones are locked. This cannot be undone.`
              : `${name} keeps their account. Tell them why in the reason; it is kept with the request.`}{" "}
            This needs a fresh authenticator check and is written to the audit log.
          </Notice>
          {completing ? null : (
            <label>
              Reason
              <textarea
                value={reason}
                maxLength={REASON_MAX}
                disabled={mutation.pending}
                onChange={(event) => setReason(event.target.value)}
              />
            </label>
          )}
          {plain ? <Notice tone="warning">{plain}</Notice> : null}
          {mutation.error && !plain ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onUncertain : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={onClose}>
              Cancel
            </Button>
            <Button disabled={mutation.pending || blank} onClick={() => void decide()}>
              {mutation.pending
                ? completing
                  ? "Deleting…"
                  : "Declining…"
                : completing
                  ? "Delete account"
                  : "Decline request"}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}
