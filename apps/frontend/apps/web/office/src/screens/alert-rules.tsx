"use client";

import {
  ALERT_RULE_FIELDS,
  alertRuleChange,
  alertRuleDrafts,
  alertRuleRefusal,
  type AlertRulesIn,
  type AlertRulesOut,
  alertRuleValue,
} from "@rada/alerts";
import { ApiError } from "@rada/api-client";
import { formatDate, formatTime } from "@rada/format";
import { Button, DetailList, Notice, PageTitle, Panel, Spinner } from "@rada/ui-web";
import { ErrorNotice, StepUpForm, useMutation, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";

type Outcome = "saved" | "unchanged" | "stale";

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : null);
const groups = [...new Set(ALERT_RULE_FIELDS.map((field) => field.group))];

function author(rules: AlertRulesOut) {
  return rules.updated_by === null ? "Seed" : `Staff account ${rules.updated_by.slice(0, 8)}`;
}

function Rules({ rules }: { rules: AlertRulesOut }) {
  return (
    <>
      {groups.map((group) => (
        <section key={group} className="panel-section" aria-label={group}>
          <h4>{group}</h4>
          <DetailList
            items={ALERT_RULE_FIELDS.filter((field) => field.group === group).map((field) => ({
              label: field.label,
              value: alertRuleValue(rules, field),
            }))}
          />
        </section>
      ))}
    </>
  );
}

function ChangeForm({
  services,
  inForce,
  onSaved,
}: {
  services: OfficeServices;
  inForce: AlertRulesOut;
  onSaved: (outcome: Outcome) => void;
}) {
  const [drafts, setDrafts] = useState<Record<string, string>>(() => alertRuleDrafts(inForce));
  const [problems, setProblems] = useState<string[]>([]);
  const [pending, setPending] = useState<AlertRulesIn | null>(null);
  const write = useMutation(
    useCallback(
      async (change: AlertRulesIn): Promise<Outcome> => {
        try {
          await services.alertRules.set(change);

          return "saved";
        } catch (caught) {
          if (codeOf(caught) === "rules_stale") {
            return "stale";
          }
          throw caught;
        }
      },
      [services],
    ),
  );
  const submit = async (change: AlertRulesIn) => {
    setPending(change);
    const result = await write.run(change);
    if (result.ok) {
      setPending(null);
      onSaved(result.value);
    }
  };
  const code = codeOf(write.error);
  const refused = alertRuleRefusal(code);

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
      aria-label="Change the alert rules"
      onSubmit={(event) => {
        event.preventDefault();
        const found = alertRuleChange(inForce, drafts);
        setProblems(found.problems);
        if (found.body === null) {
          return;
        }
        if (!found.changed) {
          onSaved("unchanged");
        } else {
          void submit(found.body);
        }
      }}
    >
      {groups.map((group) => (
        <fieldset key={group} className="stack">
          <legend>{group}</legend>
          {ALERT_RULE_FIELDS.filter((field) => field.group === group).map((field) => (
            <label key={field.name} className="stack">
              <span>
                {field.label} <span className="muted">({field.unit})</span>
              </span>
              <input
                name={field.name}
                inputMode={field.kind === "clock" ? "text" : "numeric"}
                placeholder={field.kind === "clock" ? "05:00" : undefined}
                value={drafts[field.name] ?? ""}
                onChange={(event) => setDrafts({ ...drafts, [field.name]: event.target.value })}
              />
            </label>
          ))}
        </fieldset>
      ))}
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
        {write.pending ? "Saving…" : "Save the alert rules"}
      </Button>
    </form>
  );
}

export default function AlertRulesScreen({ services }: { services: OfficeServices }) {
  const rules = useResource(
    useCallback((signal: AbortSignal) => services.alertRules.get(signal), [services]),
  );
  const [editing, setEditing] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  if (rules.loading) {
    return <Spinner label="Loading the alert rules" />;
  }
  if (rules.error || !rules.data) {
    return <ErrorNotice error={rules.error} retry={rules.reload} />;
  }
  const inForce = rules.data;
  const saved = (result: Outcome) => {
    setOutcome(result);
    if (result !== "unchanged") {
      setEditing(false);
      rules.reload();
    }
  };

  return (
    <>
      <PageTitle
        eyebrow="ALERTS"
        title="Alert rules"
        description="These thresholds decide when fleet owners hear that a tracker has gone silent or that a vehicle has stood at a terminus longer than usual. The usual wait is learned from each fleet's own trips. A change applies on the next run of the alert jobs, within minutes, and needs a fresh authenticator check."
      />
      {outcome === "saved" ? (
        <Notice>Saved. The alert jobs use the new rules from their next run.</Notice>
      ) : null}
      {outcome === "unchanged" ? (
        <Notice tone="info">Nothing changed, so nothing was saved.</Notice>
      ) : null}
      {outcome === "stale" ? (
        <Notice tone="warning">{alertRuleRefusal("rules_stale")}</Notice>
      ) : null}
      <Panel>
        <div className="panel-heading">
          <div>
            <h3>In force: version {inForce.version}</h3>
            <span>
              Since {formatDate(inForce.updated_at)} {formatTime(inForce.updated_at)},{" "}
              {author(inForce)}
            </span>
          </div>
        </div>
        {editing ? (
          <ChangeForm key={inForce.version} services={services} inForce={inForce} onSaved={saved} />
        ) : (
          <>
            <Rules rules={inForce} />
            <Button onClick={() => (setOutcome(null), setEditing(true))}>Change the rules</Button>
          </>
        )}
      </Panel>
    </>
  );
}
