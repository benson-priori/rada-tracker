"use client";

import {
  WORDING_TEXT_FIELD,
  type WordingOut,
  wordingRefusal,
  type WordingVersionOut,
} from "@rada/alerts";
import { ApiError } from "@rada/api-client";
import { formatDate, formatTime } from "@rada/format";
import { Button, Notice, PageTitle, Panel, Spinner } from "@rada/ui-web";
import {
  DataTable,
  ErrorNotice,
  Modal,
  StepUpForm,
  useMutation,
  useResource,
} from "@rada/ui-web/client";
import { useCallback, useId, useState } from "react";

import type { OfficeServices } from "../services";

const MAX_CHARS = 1000;

type Write = { kind: "save"; text: string } | { kind: "revert" };

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : null);

/** Plain words for a write the API refused before looking at the text; null for any other error. */
function refusedWrite(error: unknown): string | null {
  const code = codeOf(error);
  if (code === "guarded_writes_off") {
    return "This is a guarded wording, and changes to guarded wordings are switched off for now. It stays as approved until Rada's security notice to staff is switched on.";
  }
  if (code === "cooling_period") {
    return "Your sign-in details changed recently, so for a while your account can't change guarded wordings. Ask another staff member with this permission, or try again later.";
  }
  if (code === "staff_untrusted") {
    return "Your staff account is less than 72 hours old, or was reset in the last 72 hours, so it can't change guarded wordings yet.";
  }

  return null;
}

function SmsText({ text }: { text: string }) {
  return <p className="sms-text">{text}</p>;
}

function Placeholders({ names }: { names: readonly string[] }) {
  return names.length ? (
    <p className="muted">
      Placeholders, each used exactly once:{" "}
      {names.map((name, index) => (
        <span key={name}>
          {index ? ", " : null}
          <code>{`{${name}}`}</code>
        </span>
      ))}
    </p>
  ) : (
    <p className="muted">This wording has no placeholders.</p>
  );
}

function author(version: WordingVersionOut) {
  return version.updated_by === null
    ? "Approved seed"
    : `Staff account ${version.updated_by.slice(0, 8)}`;
}

function History({ services, wordingKey }: { services: OfficeServices; wordingKey: string }) {
  const first = useResource(
    useCallback(
      (signal: AbortSignal) => services.smsWordings.history(wordingKey, null, signal),
      [services, wordingKey],
    ),
  );
  const [older, setOlder] = useState<{ items: WordingVersionOut[]; next: number | null } | null>(
    null,
  );
  const more = useMutation(
    useCallback(
      (before: number) => services.smsWordings.history(wordingKey, before),
      [services, wordingKey],
    ),
  );
  if (first.loading) {
    return <Spinner label="Loading the history" />;
  }
  if (first.error || !first.data) {
    return <ErrorNotice error={first.error} retry={first.reload} />;
  }
  const items = [...first.data.items, ...(older?.items ?? [])];
  const next = older ? older.next : first.data.next_before;
  const loadOlder = async (before: number) => {
    const result = await more.run(before);
    if (result.ok) {
      setOlder({
        items: [...(older?.items ?? []), ...result.value.items],
        next: result.value.next_before,
      });
    }
  };

  return (
    <section className="panel-section" aria-label="History">
      <h4>History, newest first</h4>
      <ol className="stack wording-history">
        {items.map((version) => (
          <li key={version.version}>
            <strong>Version {version.version}</strong>{" "}
            <span className="muted">
              {formatDate(version.updated_at)} {formatTime(version.updated_at)}, {author(version)}
            </span>
            <SmsText text={version.text} />
          </li>
        ))}
      </ol>
      {more.error ? <ErrorNotice error={more.error} /> : null}
      {next === null ? null : (
        <Button className="ghost" disabled={more.pending} onClick={() => void loadOlder(next)}>
          {more.pending ? "Loading…" : "Show older versions"}
        </Button>
      )}
    </section>
  );
}

function WordingEditor({
  services,
  initial,
  onChanged,
}: {
  services: OfficeServices;
  initial: WordingOut;
  onChanged: () => void;
}) {
  const [wording, setWording] = useState(initial);
  const [mode, setMode] = useState<"view" | "edit" | "revert">("view");
  const [draft, setDraft] = useState(initial.text);
  const [pending, setPending] = useState<Write | null>(null);
  const [stale, setStale] = useState(false);
  const boxId = useId();
  const errorId = useId();
  const write = useMutation(
    useCallback(
      async (action: Write): Promise<{ saved: WordingOut } | { latest: WordingOut }> => {
        try {
          return {
            saved: await (action.kind === "save"
              ? services.smsWordings.save(wording.key, action.text, wording.version)
              : services.smsWordings.revert(wording.key, wording.version)),
          };
        } catch (caught) {
          if (codeOf(caught) !== "stale_version") {
            throw caught;
          }
          const all = await services.smsWordings.list();
          const latest = all.items.find((item) => item.key === wording.key);
          if (!latest) {
            throw new ApiError(404, "wording_not_found");
          }

          return { latest };
        }
      },
      [services, wording.key, wording.version],
    ),
  );
  const submit = async (action: Write) => {
    setPending(action);
    setStale(false);
    const result = await write.run(action);
    if (!result.ok) {
      return;
    }
    setPending(null);
    onChanged();
    if ("latest" in result.value) {
      setStale(true);
      setWording(result.value.latest);

      return;
    }
    setWording(result.value.saved);
    setDraft(result.value.saved.text);
    setMode("view");
  };
  const cancel = () => {
    write.reset();
    setPending(null);
    setStale(false);
    setDraft(wording.text);
    setMode("view");
  };
  const error = write.error;
  const code = codeOf(error);
  const rule =
    error instanceof ApiError && error.status === 400 ? error.fieldRule(WORDING_TEXT_FIELD) : null;
  const refused = refusedWrite(error);
  const busy = write.pending;
  const seedInForce = wording.text === wording.seed;

  return (
    <div className="stack">
      {wording.guarded ? (
        <Notice tone="warning">
          Guarded wording: this text signs people in, invites them, changes their phone or says
          where to pay. Only trusted staff can change it, and every change is texted to the other
          staff who can change wordings and to every super.
        </Notice>
      ) : null}
      <section className="panel-section" aria-label="In force">
        <h4>
          In force: version {wording.version}, since {formatDate(wording.updated_at)}{" "}
          {formatTime(wording.updated_at)}
        </h4>
        <SmsText text={wording.text} />
        <Placeholders names={wording.placeholders} />
      </section>
      {stale ? (
        <Notice tone="warning">
          Someone changed this wording since you opened it. The latest text is shown above; review
          it before you save again.
        </Notice>
      ) : null}
      {code === "step_up_required" && pending ? (
        <StepUpForm
          verify={(stepCode) => services.identity.stepUp("totp", stepCode)}
          onVerified={() => void submit(pending)}
          onCancel={cancel}
        />
      ) : mode === "edit" ? (
        <form
          className="stack"
          noValidate
          aria-label="Change the wording"
          onSubmit={(event) => {
            event.preventDefault();
            void submit({ kind: "save", text: draft });
          }}
        >
          <label htmlFor={boxId}>New wording</label>
          <textarea
            id={boxId}
            rows={4}
            maxLength={MAX_CHARS}
            value={draft}
            spellCheck
            aria-invalid={rule !== null}
            aria-describedby={rule === null ? undefined : errorId}
            onChange={(event) => {
              setDraft(event.target.value);
              write.reset();
            }}
          />
          <small className="muted">
            {draft.length} of {MAX_CHARS} characters. Rada checks the text when you save.
          </small>
          {rule === null ? null : (
            <small id={errorId} className="field-error" role="alert">
              {wordingRefusal(rule)}
            </small>
          )}
          {refused ? <Notice tone="warning">{refused}</Notice> : null}
          {error && rule === null && refused === null ? <ErrorNotice error={error} /> : null}
          <div className="form-actions">
            <Button className="ghost" disabled={busy} onClick={cancel}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || !draft.trim() || draft === wording.text}>
              {write.pending ? "Saving…" : "Save wording"}
            </Button>
          </div>
        </form>
      ) : mode === "revert" ? (
        <section className="panel-section stack" aria-label="Return to the approved seed">
          <h4>Return to the approved seed</h4>
          <SmsText text={wording.seed} />
          <Notice tone="warning">
            The approved seed becomes a new version, and texts use it from now on. The history keeps
            every earlier text.
          </Notice>
          {refused ? <Notice tone="warning">{refused}</Notice> : null}
          {error && refused === null ? <ErrorNotice error={error} /> : null}
          <div className="form-actions">
            <Button className="ghost" disabled={busy} onClick={cancel}>
              Cancel
            </Button>
            <Button disabled={busy} onClick={() => void submit({ kind: "revert" })}>
              {write.pending ? "Returning…" : "Confirm return to the seed"}
            </Button>
          </div>
        </section>
      ) : (
        <div className="form-actions">
          <Button
            className="ghost"
            disabled={seedInForce}
            onClick={() => {
              setStale(false);
              setMode("revert");
            }}
          >
            {seedInForce ? "The approved seed is in force" : "Return to the approved seed"}
          </Button>
          <Button
            onClick={() => {
              setStale(false);
              setDraft(wording.text);
              setMode("edit");
            }}
          >
            Change wording
          </Button>
        </div>
      )}
      {mode === "view" && !seedInForce ? (
        <section className="panel-section" aria-label="Approved seed">
          <h4>Approved seed</h4>
          <SmsText text={wording.seed} />
        </section>
      ) : null}
      <History key={wording.version} services={services} wordingKey={wording.key} />
    </div>
  );
}

/** Shown only to staff with `platform_settings`; the API checks it again on every call. */
export default function SmsWordingsScreen({ services }: { services: OfficeServices }) {
  const list = useResource(
    useCallback((signal: AbortSignal) => services.smsWordings.list(signal), [services]),
  );
  const [open, setOpen] = useState<WordingOut | null>(null);

  return (
    <>
      <PageTitle
        eyebrow="SMS WORDINGS"
        title="The words of every text Rada sends."
        description="Read each SMS wording and its history, change the text, or return it to the approved seed. Every change needs a fresh authenticator check and is kept in the history."
      />
      <Panel>
        <div className="panel-heading">
          <div>
            <h3>Wordings</h3>
            <span>Guarded wordings sign people in or say where to pay</span>
          </div>
        </div>
        {list.loading ? <Spinner label="Loading SMS wordings" /> : null}
        {list.error ? <ErrorNotice error={list.error} retry={list.reload} /> : null}
        {list.data ? (
          <DataTable
            rows={list.data.items}
            rowKey={(row) => row.key}
            empty={{ title: "No SMS wordings", detail: "Rada has no SMS wordings to show." }}
            columns={[
              { key: "key", label: "Wording", cell: (row) => <code>{row.key}</code> },
              { key: "text", label: "Text in force", cell: (row) => <SmsText text={row.text} /> },
              { key: "version", label: "Version", cell: (row) => row.version },
              {
                key: "guarded",
                label: "Guarded",
                cell: (row) =>
                  row.guarded ? <span className="rada-pill warning">guarded</span> : "No",
              },
              { key: "updated", label: "Changed", cell: (row) => formatDate(row.updated_at) },
              {
                key: "open",
                label: "",
                cell: (row) => (
                  <Button
                    className="ghost compact"
                    aria-label={`Open ${row.key}`}
                    onClick={() => setOpen(row)}
                  >
                    Open
                  </Button>
                ),
              },
            ]}
          />
        ) : null}
      </Panel>
      {open ? (
        <Modal title={`SMS wording ${open.key}`} wide onClose={() => setOpen(null)}>
          <WordingEditor services={services} initial={open} onChanged={list.reload} />
        </Modal>
      ) : null}
    </>
  );
}
