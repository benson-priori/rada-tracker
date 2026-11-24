"use client";

import { ApiError } from "@rada/api-client";
import { formatDate, formatTime } from "@rada/format";
import type { PendingPhoneOut, PhoneApprovedOut, PhoneDeclinedOut } from "@rada/identity";
import { Button, Notice, Panel, Spinner, StatusPill } from "@rada/ui-web";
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
const platformLabel = (platform: PendingPhoneOut["platform"]) =>
  platform === "ios" ? "iPhone" : "Android";
const registered = (at: string) => `${formatDate(at)} · ${formatTime(at)}`;
const described = (phone: PendingPhoneOut) =>
  `${phone.name} (${platformLabel(phone.platform)}, registered ${registered(phone.created_at)})`;

type Decision = "approve" | "decline";

interface Done {
  text: string;
  tone: "info" | "warning";
}

/** What the office is told after an approval, including how the technician's SMS went. */
function approved(who: string, result: PhoneApprovedOut): Done {
  switch (result.sms) {
    case "not_sent":
      return {
        tone: "info",
        text: `${who}'s phone was already approved. Nothing changed and no text was sent.`,
      };
    case "sent":
      return {
        tone: "info",
        text: `${who}'s new phone is approved. We have texted them to request a sign-in code on it.`,
      };
    case "pending":
      return {
        tone: "info",
        text: `${who}'s new phone is approved. The text asking them to request a sign-in code on it is on its way.`,
      };
    default:
      return {
        tone: "warning",
        text: `${who}'s new phone is approved, but we couldn't confirm the text reached them. Call them and ask them to request a sign-in code on it.`,
      };
  }
}

function declined(who: string, phone: PendingPhoneOut, result: PhoneDeclinedOut): Done {
  return {
    tone: "info",
    text: result.changed
      ? `${phone.name} is declined and can never sign in to ${who}'s account. Their current phone keeps working.`
      : `${phone.name} was already declined. Nothing changed.`,
  };
}

/** Technicians' replacement phones: a technician cannot sign in on a new phone until the office approves it, and the
 *  office declines one that is not theirs. */
export function PhoneApprovalsPanel({
  services,
  canApprove,
}: {
  services: OfficeServices;
  canApprove: boolean;
}) {
  const pending = useResource(
    useCallback((signal: AbortSignal) => services.phones.pending(signal), [services]),
  );
  const [chosen, setChosen] = useState<{ phone: PendingPhoneOut; decision: Decision } | null>(null);
  const [done, setDone] = useState<Done | null>(null);
  const items = pending.data?.items ?? [];
  const total = pending.data?.total ?? 0;
  const choose = (phone: PendingPhoneOut, decision: Decision) => {
    setDone(null);
    setChosen({ phone, decision });
  };
  const changed = () => {
    pending.reload();
    services.waitingPhones.refresh().catch(() => undefined);
  };

  return (
    <Panel aria-label="Phones waiting for approval">
      <div className="panel-heading">
        <div>
          <h3>Phones waiting for approval</h3>
          <span>
            A technician who changes phone can sign in on the new one only once you approve it
          </span>
        </div>
      </div>
      {done ? <Notice tone={done.tone}>{done.text}</Notice> : null}
      {pending.error ? <ErrorNotice error={pending.error} retry={pending.reload} /> : null}
      {pending.loading ? <Spinner label="Loading phones waiting for approval" /> : null}
      {!pending.loading && !pending.error && items.length === 0 ? (
        <p className="panel-section">No phone is waiting for approval.</p>
      ) : null}
      {items.length ? (
        <div className="panel-section">
          <DataTable
            rows={items}
            rowKey={(row) => row.device_id}
            columns={[
              {
                key: "technician",
                label: "Technician",
                cell: (row) => (
                  <>
                    <strong>{row.technician_name}</strong>
                    <br />
                    {row.technician_phone ?? "No phone on file"}
                  </>
                ),
              },
              {
                key: "phone",
                label: "New phone",
                cell: (row) => `${row.name} · ${platformLabel(row.platform)}`,
              },
              { key: "registered", label: "Registered", cell: (row) => registered(row.created_at) },
              {
                key: "account",
                label: "Account",
                cell: (row) => <StatusPill status={row.technician_status} />,
              },
              ...(canApprove
                ? [
                    {
                      key: "decide",
                      label: "Action",
                      cell: (row: PendingPhoneOut) => (
                        <div className="form-actions">
                          {row.technician_status === "active" ? (
                            <Button
                              aria-label={`Approve the new phone of ${row.technician_name}`}
                              onClick={() => choose(row, "approve")}
                            >
                              Approve
                            </Button>
                          ) : (
                            <small>Enable their account to approve it.</small>
                          )}
                          <Button
                            className="ghost"
                            aria-label={`Decline the new phone of ${row.technician_name}`}
                            onClick={() => choose(row, "decline")}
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
          {total > items.length ? (
            <p>
              Showing the oldest {items.length} of {total}. Approve or decline these to see the
              rest.
            </p>
          ) : null}
        </div>
      ) : null}
      {chosen ? (
        <DecidePhone
          phone={chosen.phone}
          decision={chosen.decision}
          services={services}
          onClose={() => setChosen(null)}
          onDone={(result) => {
            setChosen(null);
            setDone(result);
            changed();
          }}
          onUncertain={changed}
        />
      ) : null}
    </Panel>
  );
}

function DecidePhone({
  phone,
  decision,
  services,
  onClose,
  onDone,
  onUncertain,
}: {
  phone: PendingPhoneOut;
  decision: Decision;
  services: OfficeServices;
  onClose: () => void;
  onDone: (result: Done) => void;
  onUncertain: () => void;
}) {
  const who = phone.technician_name;
  const mutation = useMutation(
    useCallback(
      async () =>
        decision === "approve"
          ? approved(who, await services.phones.approve(phone.user_id, phone.device_id))
          : declined(who, phone, await services.phones.decline(phone.user_id, phone.device_id)),
      [services, decision, who, phone],
    ),
  );
  const decide = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onDone(result.value);
    }
  };
  const approving = decision === "approve";
  const [busy, action] = approving
    ? ["Approving…", "Approve phone"]
    : ["Declining…", "Decline phone"];

  return (
    <Modal
      title={approving ? "Approve this phone?" : "Decline this phone?"}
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
            {approving
              ? `Call ${who} on ${phone.technician_phone ?? "their number on file"} and check they changed phone before approving. ${who} will be able to sign in on ${described(phone)}. Their current phone is signed out and locked for good, and any other phone of theirs still waiting is declined.`
              : `${described(phone)} will never be able to sign in to ${who}'s account. Their current phone keeps working and nobody is texted. If it is their phone after all, they must register it again.`}{" "}
            This needs a fresh authenticator check and is written to the audit log.
          </Notice>
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onUncertain : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={onClose}>
              Cancel
            </Button>
            <Button disabled={mutation.pending} onClick={() => void decide()}>
              {mutation.pending ? busy : action}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}
