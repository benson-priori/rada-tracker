"use client";

import { can } from "@rada/access";
import type { ListParams, Me, StageOut, StageSuggestionOut } from "@rada/contracts";
import {
  aliasesFrom,
  aliasesProblem,
  candidateLine,
  nameProblem,
  radiusProblem,
  STAGE_NAME_MAX,
  STAGE_NOTE_MAX,
  STAGE_RADIUS_MAX,
  STAGE_RADIUS_MIN,
  SUGGESTION_STATUSES,
  type SuggestionStatus,
  suggestionStatusLabel,
} from "@rada/fleet";
import { formatDate } from "@rada/format";
import { Button, DetailList, Notice, PageTitle, Spinner, StatusPill } from "@rada/ui-web";
import { ErrorNotice, Modal, Records, useMutation, useResource } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { StageList, StageSettingsPanel } from "./stage-list";
import { StageRefusal } from "./stage-refusal";

const place = (row: { lat: number; lon: number }) => `${row.lat.toFixed(5)}, ${row.lon.toFixed(5)}`;

function RejectForm({
  services,
  suggestion,
  onDone,
  onCancel,
}: {
  services: OfficeServices;
  suggestion: StageSuggestionOut;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  const reject = useMutation(
    useCallback(
      (text: string) => services.stageNames.reject(suggestion.id, text),
      [services, suggestion.id],
    ),
  );
  const given = reason.trim().length > 0;

  return (
    <form
      className="stack"
      noValidate
      aria-label="Reject the suggestion"
      onSubmit={(event) => {
        event.preventDefault();
        if (given) {
          void reject.run(reason).then((result) => (result.ok ? onDone() : undefined));
        }
      }}
    >
      <label>
        Why it is not approved (shown to the fleet)
        <textarea
          maxLength={STAGE_NOTE_MAX}
          rows={3}
          required
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      {reject.error ? <StageRefusal error={reject.error} /> : null}
      <div className="form-actions">
        <Button className="ghost" disabled={reject.pending} onClick={onCancel}>
          Back
        </Button>
        <Button type="submit" disabled={reject.pending || !given}>
          {reject.pending ? "Rejecting…" : "Reject"}
        </Button>
      </div>
    </form>
  );
}

/** Approve as a new stage at the suggestion's place, or onto an approved stage near it read at its version, with
 * the name corrected if need be. */
function ApproveForm({
  services,
  suggestion,
  onDone,
  onReject,
}: {
  services: OfficeServices;
  suggestion: StageSuggestionOut;
  onDone: () => void;
  onReject: () => void;
}) {
  const [onto, setOnto] = useState<StageOut | null>(null);
  const [name, setName] = useState(suggestion.name);
  const [aliases, setAliases] = useState("");
  const [radius, setRadius] = useState("");
  const [note, setNote] = useState("");
  const [tried, setTried] = useState(false);
  const known = useResource(
    useCallback(
      (signal: AbortSignal) =>
        services.stageNames.candidates(suggestion.lat, suggestion.lon, signal),
      [services, suggestion.lat, suggestion.lon],
    ),
  );
  const pick = useMutation(
    useCallback((stageId: string) => services.stageNames.get(stageId), [services]),
  );
  const approve = useMutation(
    useCallback(
      (input: Parameters<OfficeServices["stageNames"]["approve"]>[1]) =>
        services.stageNames.approve(suggestion.id, input),
      [services, suggestion.id],
    ),
  );
  const choose = async (stageId: string | null) => {
    approve.reset();
    if (!stageId) {
      setOnto(null);
      setName(suggestion.name);
      setAliases("");

      return;
    }
    const result = await pick.run(stageId);
    if (result.ok) {
      const stage = result.value;
      setOnto(stage);
      setName(stage.name);
      setAliases(
        aliasesFrom([...stage.aliases, suggestion.name].join(", "), stage.name).join(", "),
      );
    }
  };
  const others = aliasesFrom(aliases, name);
  const problem =
    nameProblem(name) ?? aliasesProblem(others) ?? (radius.trim() ? radiusProblem(radius) : null);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    if (problem) {
      return;
    }
    const result = await approve.run({
      stage_id: onto?.id ?? null,
      version: onto?.version ?? null,
      name: name.trim(),
      aliases: others,
      radius_m: radius.trim() ? Number(radius) : null,
      note: note.trim() || null,
    });
    if (result.ok) {
      onDone();
    }
  };
  const stages = (known.data?.items ?? []).filter((item) => item.kind === "stage" && item.stage_id);
  const stops = (known.data?.items ?? []).filter((item) => item.kind === "catalogue");

  return (
    <form
      className="stack"
      noValidate
      aria-label="Approve the suggestion"
      onSubmit={(event) => void submit(event)}
    >
      {known.loading ? <Spinner label="Looking for stages nearby" /> : null}
      {known.error ? <ErrorNotice error={known.error} retry={known.reload} /> : null}
      <label>
        Approve as
        <select
          value={onto?.id ?? ""}
          disabled={pick.pending || approve.pending}
          onChange={(event) => void choose(event.target.value || null)}
        >
          <option value="">A new stage at this place</option>
          {stages.map((item) => (
            <option key={item.stage_id ?? item.name} value={item.stage_id ?? ""}>
              {`Another name for ${item.name} (${item.distance_m} m away)`}
            </option>
          ))}
        </select>
      </label>
      {pick.error ? <StageRefusal error={pick.error} /> : null}
      {stops.length ? (
        <Notice>
          Digital Matatus 2019 stops nearby: {stops.map((item) => candidateLine(item)).join("; ")}.
        </Notice>
      ) : null}
      <label>
        Name passengers see
        <input
          maxLength={STAGE_NAME_MAX}
          required
          value={name}
          aria-invalid={tried && nameProblem(name) !== null}
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <label>
        Other names, separated by commas
        <input value={aliases} onChange={(event) => setAliases(event.target.value)} />
      </label>
      <label>
        Radius in metres ({onto ? "blank keeps the stage's" : "blank takes the default"})
        <input
          type="number"
          min={STAGE_RADIUS_MIN}
          max={STAGE_RADIUS_MAX}
          step={10}
          value={radius}
          onChange={(event) => setRadius(event.target.value)}
        />
      </label>
      <label>
        Note to the fleet (optional)
        <textarea
          maxLength={STAGE_NOTE_MAX}
          rows={2}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      <Notice tone="warning">
        Once approved, every fleet&apos;s automatic zones at this place take the name on their next
        rebuild, and other fleets see it among the names known here.
      </Notice>
      {tried && problem ? <Notice tone="warning">{problem}</Notice> : null}
      {approve.error ? <StageRefusal error={approve.error} /> : null}
      <div className="form-actions">
        <Button className="ghost" disabled={approve.pending} onClick={onReject}>
          Reject instead
        </Button>
        <Button type="submit" disabled={approve.pending || pick.pending}>
          {approve.pending
            ? "Approving…"
            : onto
              ? `Approve onto ${onto.name}`
              : "Approve as a new stage"}
        </Button>
      </div>
    </form>
  );
}

function ReviewDialog({
  services,
  suggestion,
  onDecided,
  onClose,
}: {
  services: OfficeServices;
  suggestion: StageSuggestionOut;
  onDecided: () => void;
  onClose: () => void;
}) {
  const [rejecting, setRejecting] = useState(false);

  return (
    <Modal title={`"${suggestion.name}" for ${suggestion.zone_name}`} onClose={onClose} wide>
      <DetailList
        items={[
          { label: "Fleet", value: suggestion.tenant_name ?? "Not available" },
          { label: "Their zone", value: suggestion.zone_name },
          { label: "Position", value: place(suggestion) },
          { label: "Their note", value: suggestion.note ?? "None" },
          {
            label: "Suggested",
            value: `${formatDate(suggestion.suggested_at)}${suggestion.suggested_by_name ? ` by ${suggestion.suggested_by_name}` : ""}`,
          },
        ]}
      />
      {suggestion.status !== "open" ? (
        <Notice>
          This suggestion is {suggestionStatusLabel(suggestion.status).toLowerCase()}.
        </Notice>
      ) : rejecting ? (
        <RejectForm
          services={services}
          suggestion={suggestion}
          onDone={onDecided}
          onCancel={() => setRejecting(false)}
        />
      ) : (
        <ApproveForm
          services={services}
          suggestion={suggestion}
          onDone={onDecided}
          onReject={() => setRejecting(true)}
        />
      )}
    </Modal>
  );
}

function Queue({
  services,
  revision,
  onDecided,
}: {
  services: OfficeServices;
  revision: number;
  onDecided: () => void;
}) {
  const [status, setStatus] = useState<SuggestionStatus>("open");
  const [reviewing, setReviewing] = useState<StageSuggestionOut | null>(null);
  const load = useCallback(
    ({ status: _any, ...params }: ListParams, signal: AbortSignal) =>
      services.stageNames.queue({ ...params, status }, signal),
    [services, status],
  );

  return (
    <>
      <Records
        key={status}
        title="Suggestions from fleets"
        paging="numbered"
        search={false}
        revision={revision}
        load={load}
        rowKey={(row) => row.id}
        note={status === "open" ? "Oldest first, so the queue is worked in order" : "Newest first"}
        toolbar={
          <label>
            Status
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value as SuggestionStatus)}
            >
              {SUGGESTION_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {suggestionStatusLabel(value)}
                </option>
              ))}
            </select>
          </label>
        }
        columns={[
          {
            key: "name",
            label: "Suggested name",
            cell: (row) => (
              <button type="button" className="text-button" onClick={() => setReviewing(row)}>
                {row.name}
              </button>
            ),
          },
          { key: "fleet", label: "Fleet", cell: (row) => row.tenant_name ?? "Not available" },
          { key: "place", label: "Their zone", cell: (row) => row.zone_name },
          { key: "note", label: "Their note", cell: (row) => row.note ?? "" },
          {
            key: "status",
            label: "Status",
            cell: (row) => <StatusPill status={suggestionStatusLabel(row.status)} />,
          },
          {
            key: "outcome",
            label: "Outcome",
            cell: (row) => row.stage_name ?? row.decision_note ?? "",
          },
          { key: "suggested", label: "Suggested", cell: (row) => formatDate(row.suggested_at) },
        ]}
      />
      {reviewing ? (
        <ReviewDialog
          key={reviewing.id}
          services={services}
          suggestion={reviewing}
          onClose={() => setReviewing(null)}
          onDecided={() => {
            setReviewing(null);
            onDecided();
          }}
        />
      ) : null}
    </>
  );
}

/** Staff with `stage_catalogue` keep the names passengers use; the settings show with `platform_settings`. The API
 * checks both again, and asks for an emailed code before a settings change. */
export default function StageNamesScreen({
  services,
  actor,
}: {
  services: OfficeServices;
  actor: Me;
}) {
  const [revision, setRevision] = useState(0);
  const changed = useCallback(() => setRevision((value) => value + 1), []);

  return (
    <>
      <PageTitle
        eyebrow="STAGE NAMES"
        title="The names passengers use, checked before anyone sees them."
        description="Approve or reject what fleets suggest, enter names collected from customers, and keep every change on record."
      />
      <Queue services={services} revision={revision} onDecided={changed} />
      <StageList services={services} revision={revision} onChanged={changed} />
      {can(actor, "platform_settings") ? <StageSettingsPanel services={services} /> : null}
    </>
  );
}
