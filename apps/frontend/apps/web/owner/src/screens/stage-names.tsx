"use client";

import { ApiError } from "@rada/api-client";
import type {
  ListParams,
  Me,
  StageCandidateOut,
  StageSuggestionOut,
  ZoneOut,
} from "@rada/contracts";
import {
  candidateLine,
  nameProblem,
  STAGE_NAME_MAX,
  STAGE_NOTE_MAX,
  stageRefusal,
  SUGGESTION_STATUSES,
  type SuggestionStatus,
  suggestionStatusLabel,
} from "@rada/fleet";
import { formatDate, type Tone } from "@rada/format";
import { Button, Notice, PageTitle, Panel, Spinner, StatusPill } from "@rada/ui-web";
import {
  DataTable,
  ErrorNotice,
  Modal,
  Records,
  useMutation,
  useResource,
} from "@rada/ui-web/client";
import { type FormEvent, useCallback, useState } from "react";

import type { OwnerServices } from "../services";

const TONES: Record<SuggestionStatus, Tone> = {
  open: "warning",
  approved: "positive",
  rejected: "negative",
  withdrawn: "neutral",
};
const NO_ZONES: readonly ZoneOut[] = [];

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : null);

function Refusal({ error }: { error: unknown }) {
  const sentence = stageRefusal(codeOf(error));

  return sentence ? <Notice tone="warning">{sentence}</Notice> : <ErrorNotice error={error} />;
}

function Candidates({
  items,
  onPick,
}: {
  items: readonly StageCandidateOut[];
  onPick: (name: string) => void;
}) {
  if (!items.length) {
    return <p className="muted">Rada knows no stage names near this place yet.</p>;
  }

  return (
    <ul className="stack" aria-label="Names known near this place">
      {items.map((candidate) => (
        <li key={`${candidate.kind}:${candidate.stage_id ?? candidate.stop_id ?? candidate.name}`}>
          <span>{candidateLine(candidate)}</span>{" "}
          <Button className="ghost compact" onClick={() => onPick(candidate.name)}>
            Use this name
          </Button>
        </li>
      ))}
    </ul>
  );
}

function SuggestDialog({
  services,
  zone,
  onSuggested,
  onClose,
}: {
  services: OwnerServices;
  zone: ZoneOut;
  onSuggested: (made: StageSuggestionOut) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [tried, setTried] = useState(false);
  const known = useResource(
    useCallback(
      (signal: AbortSignal) => services.stageSuggestions.candidates(zone.id, signal),
      [services, zone.id],
    ),
  );
  const suggest = useMutation(
    useCallback(
      (input: { name: string; note: string | null }) =>
        services.stageSuggestions.suggest(zone.id, input.name, input.note),
      [services, zone.id],
    ),
  );
  const problem = nameProblem(name);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    if (problem) {
      return;
    }
    const result = await suggest.run({ name: name.trim(), note: note.trim() || null });
    if (result.ok) {
      onSuggested(result.value);
    }
  };

  return (
    <Modal title={`A name for ${zone.name}`} onClose={onClose} closeDisabled={suggest.pending} wide>
      <form
        className="stack"
        noValidate
        onSubmit={(event) => void submit(event)}
        aria-label="Suggest a name"
      >
        <section className="panel-section" aria-label="Names known nearby">
          <h4>Names Rada knows near here</h4>
          {known.loading ? <Spinner label="Looking for names nearby" /> : null}
          {known.error ? <ErrorNotice error={known.error} retry={known.reload} /> : null}
          {known.data ? <Candidates items={known.data.items} onPick={setName} /> : null}
        </section>
        <label>
          The name passengers use
          <input
            maxLength={STAGE_NAME_MAX}
            required
            value={name}
            aria-invalid={tried && problem !== null}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <label>
          Who uses this name, or where (optional)
          <textarea
            maxLength={STAGE_NOTE_MAX}
            rows={3}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>
        <Notice>
          Rada checks every suggestion before passengers or other fleets see the name. Once
          approved, it names this place in trips and on the live map.
        </Notice>
        {tried && problem ? <Notice tone="warning">{problem}</Notice> : null}
        {suggest.error ? <Refusal error={suggest.error} /> : null}
        <div className="form-actions">
          <Button className="ghost" disabled={suggest.pending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={suggest.pending}>
            {suggest.pending ? "Sending…" : "Send to Rada"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function WithdrawDialog({
  services,
  suggestion,
  onWithdrawn,
  onClose,
}: {
  services: OwnerServices;
  suggestion: StageSuggestionOut;
  onWithdrawn: () => void;
  onClose: () => void;
}) {
  const withdraw = useMutation(
    useCallback(() => services.stageSuggestions.withdraw(suggestion.id), [services, suggestion.id]),
  );

  return (
    <Modal
      title={`Withdraw "${suggestion.name}"?`}
      onClose={onClose}
      closeDisabled={withdraw.pending}
    >
      <p>
        Rada will not review it. You can suggest a name for {suggestion.zone_name} again at any
        time.
      </p>
      {withdraw.error ? <Refusal error={withdraw.error} /> : null}
      <div className="form-actions">
        <Button className="ghost" disabled={withdraw.pending} onClick={onClose}>
          Keep it
        </Button>
        <Button
          disabled={withdraw.pending}
          onClick={() =>
            void withdraw.run(undefined).then((result) => {
              if (result.ok) {
                onWithdrawn();
              }
            })
          }
        >
          {withdraw.pending ? "Withdrawing…" : "Withdraw"}
        </Button>
      </div>
    </Modal>
  );
}

/** For an owner or manager with `zones_edit` and no vehicle scope; the API checks both again on every call. */
export default function StageNamesScreen({ services }: { services: OwnerServices; actor: Me }) {
  const zones = useResource(
    useCallback((signal: AbortSignal) => services.positions.zones(signal), [services]),
  );
  const [suggesting, setSuggesting] = useState<ZoneOut | null>(null);
  const [withdrawing, setWithdrawing] = useState<StageSuggestionOut | null>(null);
  const [sent, setSent] = useState<StageSuggestionOut | null>(null);
  const [status, setStatus] = useState<SuggestionStatus | "">("");
  const [revision, setRevision] = useState(0);
  const load = useCallback(
    ({ status: _any, ...params }: ListParams, signal: AbortSignal) =>
      services.stageSuggestions.list({ ...params, ...(status ? { status } : {}) }, signal),
    [services, status],
  );
  const changed = () => setRevision((value) => value + 1);

  return (
    <>
      <PageTitle
        eyebrow="STAGE NAMES"
        title="The names passengers use."
        description="Suggest the name passengers use for a place your fleet serves. Rada checks each one before anyone outside your fleet sees it."
      />
      {sent ? (
        <Notice>
          {`"${sent.name}"`} for {sent.zone_name} is with Rada. You will see the decision in the
          list below.
        </Notice>
      ) : null}
      <Panel>
        <div className="panel-heading">
          <div>
            <h3>Your places</h3>
            <span>The zones your fleet published</span>
          </div>
        </div>
        {zones.error ? (
          <ErrorNotice error={zones.error} retry={zones.reload} />
        ) : zones.loading ? (
          <div className="loading-area">
            <Spinner />
          </div>
        ) : (zones.data?.items ?? NO_ZONES).length ? (
          <DataTable
            rows={zones.data?.items ?? NO_ZONES}
            rowKey={(row) => row.id}
            columns={[
              { key: "name", label: "Place", cell: (row) => <strong>{row.name}</strong> },
              { key: "main", label: "Use", cell: (row) => (row.main ? "Terminus" : "Zone") },
              {
                key: "suggest",
                label: "Name",
                cell: (row) => (
                  <Button className="ghost compact" onClick={() => setSuggesting(row)}>
                    Suggest a name
                  </Button>
                ),
              },
            ]}
          />
        ) : (
          <Notice>Publish your zones first. Names are suggested for published places only.</Notice>
        )}
      </Panel>
      <Records
        key={status}
        title="Your suggestions"
        paging="numbered"
        search={false}
        revision={revision}
        load={load}
        rowKey={(row) => row.id}
        note="Newest first, with what Rada decided and why"
        toolbar={
          <label>
            Status
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value as SuggestionStatus | "")}
            >
              <option value="">All</option>
              {SUGGESTION_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {suggestionStatusLabel(value)}
                </option>
              ))}
            </select>
          </label>
        }
        columns={[
          { key: "name", label: "Name", cell: (row) => <strong>{row.name}</strong> },
          { key: "place", label: "Place", cell: (row) => row.zone_name },
          {
            key: "status",
            label: "Status",
            cell: (row) => (
              <StatusPill status={suggestionStatusLabel(row.status)} tone={TONES[row.status]} />
            ),
          },
          {
            key: "decision",
            label: "Rada's note",
            cell: (row) =>
              row.status === "approved" && row.stage_name && row.stage_name !== row.name
                ? `Approved as "${row.stage_name}".${row.decision_note ? ` ${row.decision_note}` : ""}`
                : (row.decision_note ?? ""),
          },
          { key: "suggested", label: "Suggested", cell: (row) => formatDate(row.suggested_at) },
          {
            key: "withdraw",
            label: "",
            cell: (row) =>
              row.status === "open" ? (
                <Button className="ghost compact" onClick={() => setWithdrawing(row)}>
                  Withdraw
                </Button>
              ) : null,
          },
        ]}
      />
      {suggesting ? (
        <SuggestDialog
          key={suggesting.id}
          services={services}
          zone={suggesting}
          onClose={() => setSuggesting(null)}
          onSuggested={(made) => {
            setSuggesting(null);
            setSent(made);
            changed();
          }}
        />
      ) : null}
      {withdrawing ? (
        <WithdrawDialog
          key={withdrawing.id}
          services={services}
          suggestion={withdrawing}
          onClose={() => setWithdrawing(null)}
          onWithdrawn={() => {
            setWithdrawing(null);
            changed();
          }}
        />
      ) : null}
    </>
  );
}
