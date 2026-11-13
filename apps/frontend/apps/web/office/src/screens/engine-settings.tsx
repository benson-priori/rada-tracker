"use client";

import { ApiError } from "@rada/api-client";
import { formatDate, formatTime } from "@rada/format";
import {
  formatThreshold,
  shownThresholds,
  thresholdChanges,
  thresholdRefusal,
  type ThresholdsOut,
  type ThresholdValue,
  thresholdValue,
} from "@rada/trips";
import { Button, DetailList, Notice, PageTitle, Panel, Spinner } from "@rada/ui-web";
import { ErrorNotice, StepUpForm, useMutation, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : null);

type Change = { changes: Record<string, ThresholdValue>; note: string | null };

function author(version: ThresholdsOut) {
  return version.created_by === null ? "Seed" : `Staff account ${version.created_by.slice(0, 8)}`;
}

function Settings({ version }: { version: ThresholdsOut }) {
  const shown = shownThresholds(version);
  const groups = [...new Set(shown.map((item) => item.group))];

  return (
    <>
      {groups.map((group) => (
        <section key={group} className="panel-section" aria-label={group}>
          <h4>{group}</h4>
          <DetailList
            items={shown
              .filter((item) => item.group === group)
              .map((item) => {
                const value = thresholdValue(version, item.name);

                return {
                  label: item.label,
                  value: value === null ? "Off" : `${formatThreshold(value)} ${item.unit}`,
                };
              })}
          />
        </section>
      ))}
    </>
  );
}

function Heading({ title, detail }: { title: string; detail?: string }) {
  return (
    <div className="panel-heading">
      <div>
        <h3>{title}</h3>
        {detail ? <span>{detail}</span> : null}
      </div>
    </div>
  );
}

function ChangeForm({
  services,
  inForce,
  onSaved,
}: {
  services: OfficeServices;
  inForce: ThresholdsOut;
  onSaved: (outcome: "saved" | "unchanged" | "stale") => void;
}) {
  const shown = shownThresholds(inForce);
  const [drafts, setDrafts] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      shown.map((item) => [
        item.name,
        formatThreshold(thresholdValue(inForce, item.name)).replace(/^Off$/, ""),
      ]),
    ),
  );
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<string[]>([]);
  const [pending, setPending] = useState<Change | null>(null);
  const write = useMutation(
    useCallback(
      async (change: Change): Promise<"saved" | "unchanged" | "stale"> => {
        try {
          const set = await services.thresholds.set(inForce.version, change.changes, change.note);

          return set.changed ? "saved" : "unchanged";
        } catch (caught) {
          if (codeOf(caught) === "thresholds_stale") {
            return "stale";
          }
          throw caught;
        }
      },
      [services, inForce.version],
    ),
  );
  const submit = async (change: Change) => {
    setPending(change);
    const result = await write.run(change);
    if (result.ok) {
      setPending(null);
      onSaved(result.value);
    }
  };
  const code = codeOf(write.error);
  const refused = thresholdRefusal(code);

  if (code === "step_up_required" && pending) {
    return (
      <StepUpForm
        verify={(stepCode) => services.identity.stepUp("totp", stepCode)}
        onVerified={() => void submit(pending)}
        onCancel={() => {
          write.reset();
          setPending(null);
        }}
      />
    );
  }

  return (
    <form
      className="stack"
      noValidate
      aria-label="Change the settings"
      onSubmit={(event) => {
        event.preventDefault();
        const found = thresholdChanges(inForce, drafts);
        setProblems(found.problems);
        if (found.problems.length === 0) {
          if (Object.keys(found.changes).length === 0) {
            onSaved("unchanged");
          } else {
            void submit({ changes: found.changes, note: note.trim() || null });
          }
        }
      }}
    >
      {shown.map((item) => (
        <label key={item.name} className="stack">
          <span>
            {item.label} <span className="muted">({item.unit})</span>
          </span>
          <input
            name={item.name}
            inputMode={item.kind === "hours" ? "text" : "decimal"}
            value={drafts[item.name] ?? ""}
            onChange={(event) => setDrafts({ ...drafts, [item.name]: event.target.value })}
          />
        </label>
      ))}
      <label className="stack">
        <span>Why (optional, kept with the version)</span>
        <input
          name="note"
          maxLength={500}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      {problems.length > 0 ? (
        <Notice tone="warning">
          <ul>
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </Notice>
      ) : null}
      {refused ? <Notice tone="warning">{refused}</Notice> : null}
      {write.error && refused === null && code !== "step_up_required" ? (
        <ErrorNotice error={write.error} />
      ) : null}
      <Button type="submit" disabled={write.pending}>
        {write.pending ? "Saving…" : "Save as a new version"}
      </Button>
    </form>
  );
}

export default function EngineSettingsScreen({ services }: { services: OfficeServices }) {
  const first = useResource(
    useCallback((signal: AbortSignal) => services.thresholds.list(null, signal), [services]),
  );
  const [older, setOlder] = useState<{ items: ThresholdsOut[]; next: number | null } | null>(null);
  const [editing, setEditing] = useState(false);
  const [outcome, setOutcome] = useState<"saved" | "unchanged" | "stale" | null>(null);
  const more = useMutation(
    useCallback((before: number) => services.thresholds.list(before), [services]),
  );

  if (first.loading) {
    return <Spinner label="Loading the trip engine settings" />;
  }
  if (first.error || !first.data) {
    return <ErrorNotice error={first.error} retry={first.reload} />;
  }
  const inForce = first.data.items[0];
  const history = [...first.data.items, ...(older?.items ?? [])];
  const next = older ? older.next : first.data.next_before;
  const saved = (result: "saved" | "unchanged" | "stale") => {
    setOutcome(result);
    if (result !== "unchanged") {
      setEditing(false);
      setOlder(null);
      first.reload();
    }
  };

  return (
    <>
      <PageTitle
        eyebrow="TRIP ENGINE"
        title="Trip engine settings"
        description="These settings decide how the trip engine reads GPS into trips. A change is saved as a new version and applies to trips built after it; trips already built keep the version they were built with. Every change needs a fresh authenticator check."
      />
      {outcome === "saved" ? <Notice>Saved as a new version.</Notice> : null}
      {outcome === "unchanged" ? (
        <Notice tone="info">Nothing changed, so no new version was saved.</Notice>
      ) : null}
      {outcome === "stale" ? (
        <Notice tone="warning">{thresholdRefusal("thresholds_stale")}</Notice>
      ) : null}
      {inForce ? (
        <Panel>
          <Heading
            title={`In force: version ${inForce.version}`}
            detail={`Since ${formatDate(inForce.created_at)} ${formatTime(inForce.created_at)}, ${author(inForce)}${inForce.note ? `: ${inForce.note}` : ""}`}
          />
          {editing ? (
            <ChangeForm
              key={inForce.version}
              services={services}
              inForce={inForce}
              onSaved={saved}
            />
          ) : (
            <>
              <Settings version={inForce} />
              <Button onClick={() => (setOutcome(null), setEditing(true))}>Change settings</Button>
            </>
          )}
        </Panel>
      ) : (
        <Notice tone="warning">No version of the settings exists yet.</Notice>
      )}
      <Panel>
        <Heading title="History, newest first" />
        <ol className="stack">
          {history.map((version) => (
            <li key={version.version}>
              <strong>Version {version.version}</strong>{" "}
              <span className="muted">
                {formatDate(version.created_at)} {formatTime(version.created_at)}, {author(version)}
              </span>
              {version.note ? <p>{version.note}</p> : null}
            </li>
          ))}
        </ol>
        {more.error ? <ErrorNotice error={more.error} /> : null}
        {next === null || next === undefined ? null : (
          <Button
            className="ghost"
            disabled={more.pending}
            onClick={async () => {
              const result = await more.run(next);
              if (result.ok) {
                setOlder({
                  items: [...(older?.items ?? []), ...result.value.items],
                  next: result.value.next_before,
                });
              }
            }}
          >
            {more.pending ? "Loading…" : "Show older versions"}
          </Button>
        )}
      </Panel>
    </>
  );
}
