"use client";

import { ApiError } from "@rada/api-client";
import type { TrackerOut } from "@rada/contracts";
import { formatDate } from "@rada/format";
import { Button, Notice, Panel, Spinner } from "@rada/ui-web";
import { ErrorNotice, StepUpForm, useMutation, useResource } from "@rada/ui-web/client";
import { useCallback, useState } from "react";

import type { OfficeServices } from "../services";

interface ActionProps {
  tracker: TrackerOut;
  services: OfficeServices;
  onDone: () => void;
}

const uncertain = (error: unknown) => error instanceof ApiError && error.outcome === "unknown";
const simChanged = (error: unknown) =>
  error instanceof ApiError && error.code === "attestation_changed";

function Commission({ tracker, services, onDone }: ActionProps) {
  const [confirming, setConfirming] = useState(false);
  const mutation = useMutation(
    useCallback(
      () => services.deviceCommands.markCommissioned(tracker.imei),
      [services, tracker.imei],
    ),
  );
  const confirm = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      setConfirming(false);
      onDone();
    }
  };

  return (
    <section className="panel-section" aria-label="Commissioning">
      <div className="section-heading">
        <div>
          <h4>Commissioning</h4>
          <p>Record that the tracker passed its commissioning checks.</p>
        </div>
        {confirming ? null : (
          <Button className="ghost compact" onClick={() => setConfirming(true)}>
            Mark commissioned
          </Button>
        )}
      </div>
      {confirming ? (
        <>
          <Notice>
            {tracker.commissioned_at
              ? `This moves the commissioned date from ${formatDate(tracker.commissioned_at)} to now.`
              : "This records that the tracker passed its commissioning checks, dated now."}{" "}
            The change is written to the audit log.
          </Notice>
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onDone : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button
              className="ghost"
              disabled={mutation.pending}
              onClick={() => {
                mutation.reset();
                setConfirming(false);
              }}
            >
              Cancel
            </Button>
            <Button disabled={mutation.pending} onClick={() => void confirm()}>
              {mutation.pending ? "Saving…" : "Confirm commissioned"}
            </Button>
          </div>
        </>
      ) : null}
    </section>
  );
}

function AssignToFleet({ tracker, services, onDone }: ActionProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [tenantId, setTenantId] = useState("");
  const fleets = useResource(
    useCallback(
      (signal: AbortSignal) =>
        open
          ? services.customers.list({ status: "active", ...(search ? { q: search } : {}) }, signal)
          : Promise.resolve(null),
      [services, open, search],
    ),
  );
  const mutation = useMutation(
    useCallback(
      (id: string) => services.deviceCommands.assignToFleet(tracker.imei, id),
      [services, tracker.imei],
    ),
  );
  const chosen = fleets.data?.items.find((fleet) => fleet.id === tenantId);
  const assign = async () => {
    if (chosen && (await mutation.run(chosen.id)).ok) {
      setOpen(false);
      onDone();
    }
  };
  const cancel = () => {
    mutation.reset();
    setOpen(false);
  };

  return (
    <section className="panel-section" aria-label="Fleet">
      <div className="section-heading">
        <div>
          <h4>Fleet</h4>
          <p>Move the tracker from stock into a customer&apos;s fleet.</p>
        </div>
        {open ? null : (
          <Button className="ghost compact" onClick={() => setOpen(true)}>
            Assign to a fleet
          </Button>
        )}
      </div>
      {open ? (
        <>
          <form
            role="search"
            className="field-row"
            onSubmit={(event) => {
              event.preventDefault();
              setTenantId("");
              setSearch(query.trim());
            }}
          >
            <label>
              Find a fleet
              <input
                type="search"
                maxLength={100}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <Button className="ghost" type="submit">
              Search
            </Button>
          </form>
          {fleets.error ? <ErrorNotice error={fleets.error} retry={fleets.reload} /> : null}
          {fleets.loading ? <Spinner label="Loading active fleets" /> : null}
          <label>
            Fleet
            <select
              value={tenantId}
              disabled={mutation.pending || !fleets.data?.items.length}
              onChange={(event) => setTenantId(event.target.value)}
            >
              <option value="">
                {fleets.data && !fleets.data.items.length
                  ? "No active fleet matches"
                  : "Choose a fleet"}
              </option>
              {fleets.data?.items.map((fleet) => (
                <option key={fleet.id} value={fleet.id}>
                  {fleet.name}
                </option>
              ))}
            </select>
          </label>
          {chosen ? (
            <Notice tone="warning">
              The tracker leaves stock and joins {chosen.name}&apos;s inventory, where only that
              fleet&apos;s owner can link it to a vehicle. It cannot be moved back from this screen.
              The change is written to the audit log.
            </Notice>
          ) : null}
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onDone : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={cancel}>
              Cancel
            </Button>
            <Button disabled={mutation.pending || !chosen} onClick={() => void assign()}>
              {mutation.pending ? "Assigning…" : "Confirm assignment"}
            </Button>
          </div>
        </>
      ) : null}
    </section>
  );
}

const reportsOtherSim = (tracker: TrackerOut) =>
  tracker.attested_iccid !== null && tracker.attested_iccid !== tracker.sim_iccid;

/** Both panels use the same server decision: clear, and optionally make the reported SIM the inventory SIM. */
function useSimDecision({ tracker, services, onDone }: ActionProps, onSimChanged: () => void) {
  return useMutation(
    useCallback(
      async (acceptIccid: boolean) => {
        try {
          await services.deviceCommands.clearQuarantine(
            tracker.imei,
            acceptIccid,
            tracker.attested_iccid,
          );
        } catch (error) {
          if (simChanged(error)) {
            onSimChanged();
            onDone();
          }
          throw error;
        }
      },
      [services, tracker.imei, tracker.attested_iccid, onDone, onSimChanged],
    ),
  );
}

function SimAccept(props: ActionProps) {
  const { tracker, services, onDone } = props;
  const [confirming, setConfirming] = useState(false);
  const mutation = useSimDecision(
    props,
    useCallback(() => setConfirming(false), []),
  );
  const accept = async () => {
    const result = await mutation.run(true);
    if (result.ok) {
      setConfirming(false);
      onDone();
    }
  };
  const stepUpRequired =
    mutation.error instanceof ApiError && mutation.error.code === "step_up_required";
  const cancel = () => {
    mutation.reset();
    setConfirming(false);
  };

  return (
    <section className="panel-section" aria-label="SIM changed">
      <div className="section-heading">
        <div>
          <h4>SIM changed</h4>
          <p>
            The tracker reports SIM {tracker.attested_iccid}, but inventory has{" "}
            {tracker.sim_iccid ?? "none recorded"}. Its positions still count.
          </p>
        </div>
        {confirming ? null : (
          <Button className="ghost compact" onClick={() => setConfirming(true)}>
            Use reported SIM
          </Button>
        )}
      </div>
      {!confirming ? null : stepUpRequired ? (
        <StepUpForm
          verify={(code) => services.identity.stepUp("totp", code)}
          onVerified={() => void accept()}
          onCancel={cancel}
        />
      ) : (
        <>
          <Notice tone="warning">
            The inventory SIM becomes {tracker.attested_iccid}. Do this only if the SIM was changed
            on purpose. Accepting needs a fresh authenticator check and is written to the audit log.
          </Notice>
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onDone : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={cancel}>
              Cancel
            </Button>
            <Button disabled={mutation.pending} onClick={() => void accept()}>
              {mutation.pending ? "Saving…" : "Confirm reported SIM"}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}

function QuarantineClear(props: ActionProps) {
  const { tracker, services, onDone } = props;
  const [confirming, setConfirming] = useState(false);
  const [accept, setAccept] = useState(false);
  const mutation = useSimDecision(
    props,
    useCallback(() => setAccept(false), []),
  );
  const canAccept = reportsOtherSim(tracker);
  const clear = async () => {
    const result = await mutation.run(accept && canAccept);
    if (result.ok) {
      setConfirming(false);
      onDone();
    }
  };
  const stepUpRequired =
    mutation.error instanceof ApiError && mutation.error.code === "step_up_required";
  const cancel = () => {
    mutation.reset();
    setConfirming(false);
  };

  return (
    <section className="panel-section" aria-label="Quarantine">
      <div className="section-heading">
        <div>
          <h4>Quarantine</h4>
          <p>Positions from this tracker are not trusted until the quarantine is cleared.</p>
        </div>
        {confirming ? null : (
          <Button className="ghost compact" onClick={() => setConfirming(true)}>
            Clear quarantine
          </Button>
        )}
      </div>
      {!confirming ? null : stepUpRequired ? (
        <StepUpForm
          verify={(code) => services.identity.stepUp("totp", code)}
          onVerified={() => void clear()}
          onCancel={cancel}
        />
      ) : (
        <>
          <fieldset className="choice-group" disabled={mutation.pending}>
            <legend>Inventory SIM after clearing</legend>
            <label>
              <input
                type="radio"
                name="quarantine-sim"
                checked={!accept}
                onChange={() => setAccept(false)}
              />
              Keep the inventory SIM ({tracker.sim_iccid ?? "none recorded"})
            </label>
            <label>
              <input
                type="radio"
                name="quarantine-sim"
                checked={accept && canAccept}
                disabled={!canAccept}
                onChange={() => setAccept(true)}
              />
              Use the SIM the tracker reported ({tracker.attested_iccid ?? "none reported"})
            </label>
          </fieldset>
          <Notice tone="warning">
            From now on this tracker&apos;s positions count again for trips, zones and the live map.
            Positions stored while it was quarantined stay flagged.
            {accept && canAccept
              ? ` The inventory SIM becomes ${tracker.attested_iccid}.`
              : ""}{" "}
            Clearing needs a fresh authenticator check and is written to the audit log.
          </Notice>
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={uncertain(mutation.error) ? onDone : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" disabled={mutation.pending} onClick={cancel}>
              Cancel
            </Button>
            <Button disabled={mutation.pending} onClick={() => void clear()}>
              {mutation.pending ? "Clearing…" : "Confirm clear quarantine"}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}

/** Shown only to staff with `inventory_edit`; the API checks it again on every call. */
export function TrackerActions(props: ActionProps) {
  return (
    <Panel>
      <div className="panel-heading">
        <div>
          <h3>Inventory actions</h3>
          <span>Every change is checked by Rada and recorded in the audit log</span>
        </div>
      </div>
      <Commission {...props} />
      {props.tracker.status === "stock" && props.tracker.tenant_id === null ? (
        <AssignToFleet {...props} />
      ) : null}
      {props.tracker.quarantined ? (
        <QuarantineClear {...props} />
      ) : reportsOtherSim(props.tracker) ? (
        <SimAccept {...props} />
      ) : null}
    </Panel>
  );
}
