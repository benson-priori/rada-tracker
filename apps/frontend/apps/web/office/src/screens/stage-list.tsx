"use client";

import { ApiError } from "@rada/api-client";
import type { ListParams, StageCandidateOut, StageOut } from "@rada/contracts";
import {
  candidateLine,
  readStageForm,
  STAGE_NAME_MAX,
  STAGE_NOTE_MAX,
  STAGE_RADIUS_MAX,
  STAGE_RADIUS_MIN,
  stageChangeLabel,
  type StageForm,
  stageSourceLabel,
  type StageStatus,
} from "@rada/fleet";
import { formatDate } from "@rada/format";
import { Button, DetailList, Notice, Panel, Spinner, StatusPill } from "@rada/ui-web";
import {
  DataTable,
  ErrorNotice,
  Modal,
  Records,
  useMutation,
  useResource,
} from "@rada/ui-web/client";
import { type FormEvent, useCallback, useState } from "react";

import type { OfficeServices } from "../services";
import { OfficeStepUp } from "./email-step-up";
import { StageRefusal } from "./stage-refusal";

const BLANK: StageForm = { name: "", aliases: "", lat: "", lon: "", radius: "", reason: "" };

const formOf = (stage: StageOut): StageForm => ({
  name: stage.name,
  aliases: stage.aliases.join(", "),
  lat: String(stage.lat),
  lon: String(stage.lon),
  radius: String(stage.radius_m),
  reason: "",
});

function StageFields({
  form,
  onChange,
  radiusHint,
  reasonLabel,
  locked = false,
}: {
  form: StageForm;
  onChange: (form: StageForm) => void;
  radiusHint: string;
  reasonLabel: string;
  locked?: boolean;
}) {
  const field = (key: keyof StageForm) => (text: string) => onChange({ ...form, [key]: text });

  return (
    <>
      <label>
        Name passengers use
        <input
          maxLength={STAGE_NAME_MAX}
          required
          value={form.name}
          onChange={(event) => field("name")(event.target.value)}
        />
      </label>
      <label>
        Other names, separated by commas
        <input value={form.aliases} onChange={(event) => field("aliases")(event.target.value)} />
      </label>
      <div className="two-columns">
        <label>
          Latitude
          <input
            inputMode="decimal"
            value={form.lat}
            readOnly={locked}
            onChange={(event) => field("lat")(event.target.value)}
          />
        </label>
        <label>
          Longitude
          <input
            inputMode="decimal"
            value={form.lon}
            readOnly={locked}
            onChange={(event) => field("lon")(event.target.value)}
          />
        </label>
      </div>
      <label>
        Radius in metres ({radiusHint})
        <input
          type="number"
          min={STAGE_RADIUS_MIN}
          max={STAGE_RADIUS_MAX}
          step={10}
          value={form.radius}
          onChange={(event) => field("radius")(event.target.value)}
        />
      </label>
      <label>
        {reasonLabel}
        <textarea
          maxLength={STAGE_NOTE_MAX}
          rows={2}
          required
          value={form.reason}
          onChange={(event) => field("reason")(event.target.value)}
        />
      </label>
    </>
  );
}

function Problems({ problems }: { problems: readonly string[] }) {
  return problems.length ? (
    <Notice tone="warning">
      <ul>
        {problems.map((problem) => (
          <li key={problem}>{problem}</li>
        ))}
      </ul>
    </Notice>
  ) : null;
}

type Confirmed = { catalogue: string; stopId: string; name: string } | null;

/** A name collected from customers, drivers or conductors, or a 2019 catalogue stop confirmed as it stands. */
function CreateDialog({
  services,
  onCreated,
  onClose,
}: {
  services: OfficeServices;
  onCreated: (stage: StageOut) => void;
  onClose: () => void;
}) {
  const [form, setForm] = useState<StageForm>(BLANK);
  const [confirmed, setConfirmed] = useState<Confirmed>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const lookup = useMutation(
    useCallback(
      (point: { lat: number; lon: number }) => services.stageNames.candidates(point.lat, point.lon),
      [services],
    ),
  );
  const [nearby, setNearby] = useState<readonly StageCandidateOut[] | null>(null);
  const create = useMutation(
    useCallback(
      (input: Parameters<OfficeServices["stageNames"]["create"]>[0]) =>
        services.stageNames.create(input),
      [services],
    ),
  );
  const look = async () => {
    const lat = Number(form.lat);
    const lon = Number(form.lon);
    if (form.lat.trim() && form.lon.trim() && Number.isFinite(lat) && Number.isFinite(lon)) {
      const result = await lookup.run({ lat, lon });
      setNearby(result.ok ? result.value.items : null);
    } else {
      setProblems(["Type the place's latitude and longitude to look for names near it."]);
    }
  };
  const confirmStop = (candidate: StageCandidateOut) => {
    if (candidate.catalogue && candidate.stop_id) {
      setConfirmed({
        catalogue: candidate.catalogue,
        stopId: candidate.stop_id,
        name: candidate.name,
      });
      setForm({
        ...form,
        name: candidate.name,
        lat: String(candidate.lat),
        lon: String(candidate.lon),
      });
    }
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const read = readStageForm(form, false);
    if (!read.ok) {
      setProblems(read.problems);

      return;
    }
    setProblems([]);
    const result = await create.run({
      ...read.value,
      source: confirmed ? "catalogue" : "customer",
      catalogue: confirmed?.catalogue ?? null,
      stop_id: confirmed?.stopId ?? null,
    });
    if (result.ok) {
      onCreated(result.value);
    }
  };

  return (
    <Modal title="Add a stage" onClose={onClose} closeDisabled={create.pending} wide>
      <form
        className="stack"
        noValidate
        aria-label="Add a stage"
        onSubmit={(event) => void submit(event)}
      >
        {confirmed ? (
          <Notice>
            Confirming the Digital Matatus 2019 stop {confirmed.stopId}. Its position is kept as the
            catalogue has it.{" "}
            <Button className="ghost compact" onClick={() => setConfirmed(null)}>
              Enter a name from customers instead
            </Button>
          </Notice>
        ) : null}
        <StageFields
          form={form}
          onChange={setForm}
          locked={confirmed !== null}
          radiusHint="blank takes the default"
          reasonLabel="Where the name comes from (who uses it, how it was collected)"
        />
        <div>
          <Button className="ghost compact" disabled={lookup.pending} onClick={() => void look()}>
            {lookup.pending ? "Looking…" : "Look for names near this position"}
          </Button>
        </div>
        {lookup.error ? <ErrorNotice error={lookup.error} /> : null}
        {nearby ? (
          nearby.length ? (
            <ul className="stack" aria-label="Names near this position">
              {nearby.map((candidate) => (
                <li
                  key={`${candidate.kind}:${candidate.stage_id ?? candidate.stop_id ?? candidate.name}`}
                >
                  {candidateLine(candidate)}{" "}
                  {candidate.kind === "catalogue" ? (
                    <Button className="ghost compact" onClick={() => confirmStop(candidate)}>
                      Confirm this stop
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No stage or catalogue stop is known near this position.</p>
          )
        ) : null}
        <Problems problems={problems} />
        {create.error ? <StageRefusal error={create.error} /> : null}
        <div className="form-actions">
          <Button className="ghost" disabled={create.pending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.pending}>
            {create.pending ? "Adding…" : "Add the stage"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function EditForm({
  services,
  stage,
  onSaved,
}: {
  services: OfficeServices;
  stage: StageOut;
  onSaved: (stage: StageOut) => void;
}) {
  const [form, setForm] = useState<StageForm>(() => formOf(stage));
  const [problems, setProblems] = useState<string[]>([]);
  const save = useMutation(
    useCallback(
      (input: Parameters<OfficeServices["stageNames"]["update"]>[1]) =>
        services.stageNames.update(stage.id, input),
      [services, stage.id],
    ),
  );
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const read = readStageForm(form, true);
    if (!read.ok) {
      setProblems(read.problems);

      return;
    }
    setProblems([]);
    const result = await save.run({
      ...read.value,
      radius_m: read.value.radius_m ?? stage.radius_m,
      version: stage.version,
    });
    if (result.ok) {
      onSaved(result.value);
    }
  };

  return (
    <form
      className="stack"
      noValidate
      aria-label="Edit the stage"
      onSubmit={(event) => void submit(event)}
    >
      <StageFields
        form={form}
        onChange={setForm}
        radiusHint={`${STAGE_RADIUS_MIN} to ${STAGE_RADIUS_MAX}`}
        reasonLabel="Why it changes"
      />
      <Problems problems={problems} />
      {save.error ? <StageRefusal error={save.error} /> : null}
      <Button type="submit" disabled={save.pending}>
        {save.pending ? "Saving…" : `Save as version ${stage.version + 1}`}
      </Button>
    </form>
  );
}

function StatusForm({
  services,
  stage,
  onSaved,
}: {
  services: OfficeServices;
  stage: StageOut;
  onSaved: (stage: StageOut) => void;
}) {
  const [reason, setReason] = useState("");
  const target: StageStatus = stage.status === "active" ? "retired" : "active";
  const change = useMutation(
    useCallback(
      (why: string) =>
        services.stageNames.setStatus(stage.id, {
          version: stage.version,
          status: target,
          reason: why.trim(),
        }),
      [services, stage.id, stage.version, target],
    ),
  );
  const given = reason.trim().length > 0;

  return (
    <form
      className="stack"
      noValidate
      aria-label={target === "retired" ? "Retire the stage" : "Restore the stage"}
      onSubmit={(event) => {
        event.preventDefault();
        if (given) {
          void change.run(reason).then((result) => (result.ok ? onSaved(result.value) : undefined));
        }
      }}
    >
      <p>
        {target === "retired"
          ? "A retired stage no longer names zones or appears among the names known nearby. Its history is kept, and it can be restored."
          : "Restoring brings the name back for zones and for the names known nearby."}
      </p>
      <label>
        Why
        <input
          maxLength={STAGE_NOTE_MAX}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      {change.error ? <StageRefusal error={change.error} /> : null}
      <Button className="ghost" type="submit" disabled={change.pending || !given}>
        {change.pending
          ? "Saving…"
          : target === "retired"
            ? "Retire the stage"
            : "Restore the stage"}
      </Button>
    </form>
  );
}

function History({ services, stage }: { services: OfficeServices; stage: StageOut }) {
  const history = useResource(
    useCallback(
      (signal: AbortSignal) => {
        void stage.version;

        return services.stageNames.history(stage.id, signal);
      },
      [services, stage.id, stage.version],
    ),
  );
  if (history.loading) {
    return <Spinner label="Loading the history" />;
  }
  if (history.error) {
    return <ErrorNotice error={history.error} retry={history.reload} />;
  }

  return (
    <DataTable
      rows={history.data?.items ?? []}
      rowKey={(row) => String(row.version)}
      columns={[
        { key: "version", label: "Version", cell: (row) => row.version },
        {
          key: "change",
          label: "Change",
          cell: (row) =>
            `${stageChangeLabel(row.change)}${row.tenant_name ? ` (${row.tenant_name})` : ""}`,
        },
        {
          key: "name",
          label: "Names",
          cell: (row) => [row.name, ...row.aliases].join(", "),
        },
        { key: "radius", label: "Radius", cell: (row) => `${row.radius_m} m` },
        { key: "reason", label: "Why", cell: (row) => row.reason ?? "" },
        {
          key: "when",
          label: "When",
          cell: (row) =>
            `${formatDate(row.changed_at)}${row.changed_by_name ? `, ${row.changed_by_name}` : ""}`,
        },
      ]}
    />
  );
}

function StageDialog({
  services,
  stage,
  onChanged,
  onClose,
}: {
  services: OfficeServices;
  stage: StageOut;
  onChanged: (stage: StageOut) => void;
  onClose: () => void;
}) {
  return (
    <Modal title={stage.name} onClose={onClose} wide>
      <DetailList
        items={[
          { label: "Status", value: <StatusPill status={stage.status} /> },
          { label: "Other names", value: stage.aliases.join(", ") || "None" },
          { label: "Source", value: stageSourceLabel(stage.source) },
          {
            label: "Catalogue stop",
            value: stage.stop_id ? `${stage.catalogue ?? ""} ${stage.stop_id}` : "None",
          },
          { label: "Position", value: `${stage.lat.toFixed(5)}, ${stage.lon.toFixed(5)}` },
          { label: "Radius", value: `${stage.radius_m} m` },
          {
            label: "Version",
            value: `${stage.version}, ${formatDate(stage.updated_at)}${stage.updated_by_name ? ` by ${stage.updated_by_name}` : ""}`,
          },
        ]}
      />
      {stage.status === "active" ? (
        <section className="panel-section" aria-label="Edit">
          <h4>Edit</h4>
          <EditForm key={stage.version} services={services} stage={stage} onSaved={onChanged} />
        </section>
      ) : null}
      <section
        className="panel-section"
        aria-label={stage.status === "active" ? "Retire" : "Restore"}
      >
        <h4>{stage.status === "active" ? "Retire" : "Restore"}</h4>
        <StatusForm key={stage.version} services={services} stage={stage} onSaved={onChanged} />
      </section>
      <section className="panel-section" aria-label="History">
        <h4>History</h4>
        <History services={services} stage={stage} />
      </section>
    </Modal>
  );
}

/** `revision` is shared with the queue: an approval changes a stage, and a stage change can settle a review. */
export function StageList({
  services,
  revision,
  onChanged,
}: {
  services: OfficeServices;
  revision: number;
  onChanged: () => void;
}) {
  const [status, setStatus] = useState<StageStatus | "">("active");
  const [open, setOpen] = useState<StageOut | null>(null);
  const [adding, setAdding] = useState(false);
  const load = useCallback(
    ({ status: _any, ...params }: ListParams, signal: AbortSignal) =>
      services.stageNames.list({ ...params, ...(status ? { status } : {}) }, signal),
    [services, status],
  );
  const changed = (stage: StageOut) => {
    setOpen(stage);
    onChanged();
  };

  return (
    <>
      <Records
        key={status}
        title="Stages"
        paging="numbered"
        searchMaxLength={STAGE_NAME_MAX}
        searchPlaceholder="Any part of a name"
        revision={revision}
        load={load}
        rowKey={(row) => row.id}
        note="By name. Every fleet's automatic zones take these names."
        toolbar={
          <>
            <label>
              Status
              <select
                value={status}
                onChange={(event) => setStatus(event.target.value as StageStatus | "")}
              >
                <option value="active">Active</option>
                <option value="retired">Retired</option>
                <option value="">All</option>
              </select>
            </label>
            <Button onClick={() => setAdding(true)}>Add a stage</Button>
          </>
        }
        columns={[
          {
            key: "name",
            label: "Name",
            cell: (row) => (
              <button type="button" className="text-button" onClick={() => setOpen(row)}>
                {row.name}
              </button>
            ),
          },
          { key: "aliases", label: "Other names", cell: (row) => row.aliases.join(", ") },
          { key: "source", label: "Source", cell: (row) => stageSourceLabel(row.source) },
          { key: "radius", label: "Radius", cell: (row) => `${row.radius_m} m` },
          { key: "status", label: "Status", cell: (row) => <StatusPill status={row.status} /> },
          { key: "updated", label: "Updated", cell: (row) => formatDate(row.updated_at) },
        ]}
      />
      {adding ? (
        <CreateDialog
          services={services}
          onClose={() => setAdding(false)}
          onCreated={(stage) => {
            setAdding(false);
            changed(stage);
          }}
        />
      ) : null}
      {open ? (
        <StageDialog
          key={open.id}
          services={services}
          stage={open}
          onChanged={changed}
          onClose={() => setOpen(null)}
        />
      ) : null}
    </>
  );
}

/** `platform_settings` and a fresh emailed code, both checked again by the API. */
export function StageSettingsPanel({ services }: { services: OfficeServices }) {
  const current = useResource(
    useCallback((signal: AbortSignal) => services.stageNames.settings(signal), [services]),
  );
  const [within, setWithin] = useState<string | null>(null);
  const [radius, setRadius] = useState<string | null>(null);
  const [pending, setPending] = useState<{
    candidates_within_m: number;
    radius_default_m: number;
  } | null>(null);
  const save = useMutation(
    useCallback(
      (input: { candidates_within_m: number; radius_default_m: number }) =>
        services.stageNames.setSettings(input),
      [services],
    ),
  );
  const shown = current.data;
  const withinText = within ?? String(shown?.candidates_within_m ?? "");
  const radiusText = radius ?? String(shown?.radius_default_m ?? "");
  const input = { candidates_within_m: Number(withinText), radius_default_m: Number(radiusText) };
  const valid =
    Number.isInteger(input.candidates_within_m) &&
    input.candidates_within_m >= 50 &&
    input.candidates_within_m <= 2000 &&
    Number.isInteger(input.radius_default_m) &&
    input.radius_default_m >= STAGE_RADIUS_MIN &&
    input.radius_default_m <= STAGE_RADIUS_MAX;
  const submit = async (value: { candidates_within_m: number; radius_default_m: number }) => {
    setPending(value);
    const result = await save.run(value);
    if (result.ok) {
      setPending(null);
      setWithin(null);
      setRadius(null);
      current.reload();
    }
  };
  const needsStepUp = save.error instanceof ApiError && save.error.code === "step_up_required";

  return (
    <Panel>
      <div className="panel-heading">
        <div>
          <h3>Settings</h3>
          <span>
            {shown
              ? `Last changed ${formatDate(shown.updated_at)}${shown.updated_by_name ? ` by ${shown.updated_by_name}` : ""}`
              : "Loading"}
          </span>
        </div>
      </div>
      {current.error ? <ErrorNotice error={current.error} retry={current.reload} /> : null}
      {needsStepUp && pending ? (
        <OfficeStepUp
          services={services}
          onVerified={() => void submit(pending)}
          onCancel={() => {
            save.reset();
            setPending(null);
          }}
        />
      ) : shown ? (
        <form
          className="panel-body stack"
          noValidate
          aria-label="Stage name settings"
          onSubmit={(event) => {
            event.preventDefault();
            if (valid) {
              void submit(input);
            }
          }}
        >
          <label>
            How far the forms look for names, in metres (50 to 2000)
            <input
              type="number"
              min={50}
              max={2000}
              step={50}
              value={withinText}
              onChange={(event) => setWithin(event.target.value)}
            />
          </label>
          <label>
            A new stage&apos;s radius when none is given, in metres ({STAGE_RADIUS_MIN} to{" "}
            {STAGE_RADIUS_MAX})
            <input
              type="number"
              min={STAGE_RADIUS_MIN}
              max={STAGE_RADIUS_MAX}
              step={10}
              value={radiusText}
              onChange={(event) => setRadius(event.target.value)}
            />
          </label>
          {!valid ? (
            <Notice tone="warning">Use whole numbers within the ranges shown.</Notice>
          ) : null}
          {save.error && !needsStepUp ? <ErrorNotice error={save.error} /> : null}
          <Button type="submit" disabled={save.pending || !valid}>
            {save.pending ? "Saving…" : "Save the settings"}
          </Button>
        </form>
      ) : null}
    </Panel>
  );
}
