"use client";

import { ApiError } from "@rada/api-client";
import { formatDate, formatTime } from "@rada/format";
import type { PhoneAutoApprovalItem } from "@rada/identity";
import { Button, Notice, Panel, Spinner } from "@rada/ui-web";
import {
  DataTable,
  ErrorNotice,
  Modal,
  StepUpForm,
  useMutation,
  useResource,
} from "@rada/ui-web/client";
import { type ReactNode, useCallback, useState } from "react";

import type { OfficeServices } from "../services";

const EAT_OFFSET_MS = 3 * 60 * 60 * 1000;
const todayInEat = () => new Date(Date.now() + EAT_OFFSET_MS).toISOString().slice(0, 10);
const endOfDayInEat = (day: string) => `${day}T23:59:59+03:00`;

const REFUSALS: Record<string, string> = {
  until_invalid: "Pick today or a later day.",
  technician_unknown: "That account is not a technician's.",
  user_disabled: "This technician's account is disabled. Enable it before switching this on.",
  rate_limited: "Too many changes just now. Wait a little and try again.",
};

const stepUpRequired = (error: unknown) =>
  error instanceof ApiError && error.code === "step_up_required";
const refusal = (error: unknown) =>
  error instanceof ApiError ? REFUSALS[error.code ?? ""] : undefined;
const technicianName = (row: { name: string | null }) => row.name ?? "Unnamed technician";

/** Technicians whose new phones skip the office until a date, as a store review account needs. */
export function PhoneAutoApprovalsPanel({
  services,
  canApprove,
}: {
  services: OfficeServices;
  canApprove: boolean;
}) {
  const list = useResource(
    useCallback((signal: AbortSignal) => services.phones.autoApprovals(signal), [services]),
  );
  const [modal, setModal] = useState<{ off: PhoneAutoApprovalItem } | "on" | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const items = list.data?.items ?? [];
  const finish = (text: string) => {
    setModal(null);
    setDone(text);
    list.reload();
  };

  return (
    <Panel aria-label="Phones approved automatically">
      <div className="panel-heading">
        <div>
          <h3>Phones approved automatically</h3>
          <span>Until the date shown, a new phone these technicians register works at once</span>
        </div>
        {canApprove ? (
          <Button
            onClick={() => {
              setDone(null);
              setModal("on");
            }}
          >
            Turn on
          </Button>
        ) : null}
      </div>
      {done ? <Notice tone="info">{done}</Notice> : null}
      {list.error ? <ErrorNotice error={list.error} retry={list.reload} /> : null}
      {list.loading ? <Spinner label="Loading phones approved automatically" /> : null}
      {!list.loading && !list.error && items.length === 0 ? (
        <p className="panel-section">No technician's phones are approved automatically.</p>
      ) : null}
      {items.length ? (
        <div className="panel-section">
          <DataTable
            rows={items}
            rowKey={(row) => row.user_id}
            columns={[
              {
                key: "technician",
                label: "Technician",
                cell: (row) => (
                  <>
                    <strong>{technicianName(row)}</strong>
                    <br />
                    {row.phone ?? "No phone on file"}
                  </>
                ),
              },
              { key: "until", label: "Until", cell: (row) => formatDate(row.until) },
              {
                key: "set",
                label: "Turned on",
                cell: (row) => `${formatDate(row.set_at)} · ${formatTime(row.set_at)}`,
              },
              ...(canApprove
                ? [
                    {
                      key: "off",
                      label: "Action",
                      cell: (row: PhoneAutoApprovalItem) => (
                        <Button
                          className="ghost"
                          aria-label={`Turn off automatic approval for ${technicianName(row)}`}
                          onClick={() => {
                            setDone(null);
                            setModal({ off: row });
                          }}
                        >
                          Turn off
                        </Button>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        </div>
      ) : null}
      {modal === "on" ? (
        <TurnOn services={services} onClose={() => setModal(null)} onDone={finish} />
      ) : null}
      {modal && modal !== "on" ? (
        <Switch
          title="Turn off automatic approval?"
          action="Turn off"
          busy="Turning off…"
          services={services}
          run={async () => {
            await services.phones.stopAutoApprove(modal.off.user_id);

            return `${technicianName(modal.off)}'s new phones wait for your approval again.`;
          }}
          onClose={() => setModal(null)}
          onDone={finish}
        >
          <Notice tone="warning">
            A new phone {technicianName(modal.off)} registers will wait for your approval again.
            Phones already approved keep working. This needs a fresh authenticator check and is
            written to the audit log.
          </Notice>
        </Switch>
      ) : null}
    </Panel>
  );
}

function TurnOn({
  services,
  onClose,
  onDone,
}: {
  services: OfficeServices;
  onClose: () => void;
  onDone: (text: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [userId, setUserId] = useState("");
  const [day, setDay] = useState("");
  const found = useResource(
    useCallback(
      (signal: AbortSignal) =>
        services.identity.technicians({ q: query || undefined, limit: 20 }, signal),
      [services, query],
    ),
  );
  const technicians = (found.data?.items ?? []).filter((t) => t.status === "active");
  const chosen = technicians.find((t) => t.id === userId);

  return (
    <Switch
      title="Approve a technician's new phones automatically?"
      action="Turn on"
      busy="Turning on…"
      services={services}
      ready={Boolean(chosen && day)}
      run={async () => {
        const result = await services.phones.autoApprove(userId, endOfDayInEat(day));

        return `Until the end of ${formatDate(result.until)}, a new phone ${technicianName(chosen ?? { name: null })} registers works at once.`;
      }}
      onClose={onClose}
      onDone={onDone}
    >
      <form
        className="form-actions"
        onSubmit={(event) => {
          event.preventDefault();
          setQuery(search.trim());
        }}
      >
        <label>
          Find a technician
          <input value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        <Button type="submit" className="ghost">
          Search
        </Button>
      </form>
      {found.error ? <ErrorNotice error={found.error} retry={found.reload} /> : null}
      <label>
        Technician
        <select value={userId} onChange={(event) => setUserId(event.target.value)}>
          <option value="">{found.loading ? "Loading technicians…" : "Choose a technician"}</option>
          {technicians.map((t) => (
            <option key={t.id} value={t.id}>
              {`${technicianName(t)} · ${t.phone ?? "No phone on file"}`}
            </option>
          ))}
        </select>
      </label>
      <label>
        Approve new phones until the end of
        <input
          type="date"
          min={todayInEat()}
          value={day}
          onChange={(event) => setDay(event.target.value)}
        />
      </label>
      <Notice tone="warning">
        Until that day ends (East Africa Time), any new phone this technician registers can sign in
        at once without your approval. Use it only for an
        account you control, such as a store review account. This needs a fresh authenticator check
        and is written to the audit log.
      </Notice>
    </Switch>
  );
}

function Switch({
  title,
  action,
  busy,
  services,
  ready = true,
  run,
  onClose,
  onDone,
  children,
}: {
  title: string;
  action: string;
  busy: string;
  services: OfficeServices;
  ready?: boolean;
  run: () => Promise<string>;
  onClose: () => void;
  onDone: (text: string) => void;
  children: ReactNode;
}) {
  const mutation = useMutation(useCallback(async () => run(), [run]));
  const submit = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onDone(result.value);
    }
  };
  const refused = refusal(mutation.error);

  return (
    <Modal title={title} onClose={onClose} closeDisabled={mutation.pending}>
      {stepUpRequired(mutation.error) ? (
        <StepUpForm
          verify={(code) => services.identity.stepUp("totp", code)}
          onVerified={() => void submit()}
          onCancel={onClose}
        />
      ) : (
        <>
          {children}
          {refused ? <Notice tone="warning">{refused}</Notice> : null}
          {mutation.error && !refused ? <ErrorNotice error={mutation.error} /> : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={onClose}>
              Cancel
            </Button>
            <Button disabled={mutation.pending || !ready} onClick={() => void submit()}>
              {mutation.pending ? busy : action}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}
