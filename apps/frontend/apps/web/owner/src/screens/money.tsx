"use client";

import { ApiError } from "@rada/api-client";
import type { ListParams, Me, PaymentsHesabu } from "@rada/contracts";
import { formatMoney, parseMoney } from "@rada/format";
import type { RecordCash } from "@rada/payments";
import { Button, Notice, PageTitle, Panel, Spinner } from "@rada/ui-web";
import { ErrorNotice, Modal, Records, useMutation, useResource } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useEffect, useState } from "react";

import type { OwnerServices } from "../services";

function CashEntry({
  row,
  day,
  services,
  onClose,
}: {
  row: PaymentsHesabu;
  day: string;
  services: OwnerServices;
  onClose: () => void;
}) {
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [invalid, setInvalid] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const current = useResource(
    useCallback(
      (signal: AbortSignal) => services.cash.current(row.vehicle_id, day, signal),
      [services, row.vehicle_id, day],
    ),
  );
  const mutation = useMutation(
    useCallback((input: RecordCash) => services.paymentCommands.recordCash(input), [services]),
  );
  const requiresReload =
    mutation.error instanceof ApiError &&
    (mutation.error.status === 409 || mutation.error.outcome === "unknown");
  const reloadCurrent = () => {
    mutation.reset();
    current.reload();
  };
  useEffect(() => {
    if (current.data) {
      setAmount(String(current.data.amount_cents / 100));
      setNote(current.data.note ?? "");
    }
  }, [current.data]);
  const close = () => {
    if (mutation.pending) {
      return;
    }
    if (!amount && !note) {
      onClose();
    } else {
      setConfirmDiscard(true);
    }
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cents = parseMoney(amount);
    if (cents === null) {
      setInvalid(true);

      return;
    }
    const result = await mutation.run({
      vehicleId: row.vehicle_id,
      day,
      amountCents: cents,
      note,
      version: current.data?.version ?? null,
    });
    if (result.ok) {
      onClose();
    }
  };

  return (
    <Modal title={`Cash handed in · ${row.plate}`} onClose={close}>
      {confirmDiscard ? (
        <Notice>
          <p>Discard this unsaved cash entry? The recorded amount will not change.</p>
          <div className="form-actions">
            <Button onClick={() => setConfirmDiscard(false)}>Keep editing</Button>
            <Button className="danger" onClick={onClose}>
              Discard entry
            </Button>
          </div>
        </Notice>
      ) : null}
      {current.loading ? (
        <Spinner />
      ) : current.error ? (
        <ErrorNotice error={current.error} retry={current.reload} />
      ) : (
        <form onSubmit={(event) => void submit(event)}>
          <p>
            Record the total cash handed in for operating day <strong>{day}</strong>. This replaces
            the previously recorded amount for that day.
          </p>
          <label>
            Total cash, KSh
            <input
              inputMode="decimal"
              required
              value={amount}
              maxLength={15}
              onChange={(event) => {
                setAmount(event.target.value);
                setInvalid(false);
              }}
            />
          </label>
          <label>
            Note
            <textarea
              maxLength={200}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          {invalid ? (
            <Notice tone="error">
              Enter a non-negative amount with at most two decimal places.
            </Notice>
          ) : null}
          {mutation.error ? (
            <ErrorNotice
              error={mutation.error}
              retry={requiresReload ? reloadCurrent : undefined}
            />
          ) : null}
          <div className="form-actions">
            <Button className="ghost" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.pending || requiresReload}>
              {mutation.pending ? "Saving…" : "Save cash total"}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}

export default function Money({ services, actor }: { services: OwnerServices; actor: Me }) {
  const [selected, setSelected] = useState<PaymentsHesabu | null>(null);
  const [revision, setRevision] = useState(0);
  const day = useResource(
    useCallback(
      (signal: AbortSignal) =>
        services.reports.list(
          {
            days: 1,
          },
          signal,
        ),
      [services],
    ),
  );
  const operatingDay = day.data?.items.at(-1)?.day;
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => {
      void revision;

      return services.payments.list(params, signal);
    },
    [services, revision],
  );
  const unmatched = useCallback(
    (params: ListParams, signal: AbortSignal) => services.unmatched.list(params, signal),
    [services],
  );
  const close = () => {
    setSelected(null);
    setRevision((value) => value + 1);
  };

  return (
    <>
      <PageTitle
        eyebrow="HESABU"
        title="Every shilling in view."
        description="Compare expected takings, matched M-Pesa and recorded cash for the current operating day."
      />
      {day.error ? <ErrorNotice error={day.error} retry={day.reload} /> : null}
      <Records
        title="Vehicle takings"
        load={load}
        rowKey={(row) => row.vehicle_id}
        columns={[
          {
            key: "plate",
            label: "Vehicle",
            cell: (row) => <strong>{row.plate}</strong>,
          },
          {
            key: "trips",
            label: "Trips",
            cell: (row) => row.trips,
          },
          {
            key: "expected",
            label: "Expected",
            cell: (row) => formatMoney(row.expected_cents),
          },
          {
            key: "mpesa",
            label: "M-Pesa",
            cell: (row) => formatMoney(row.mpesa_cents),
          },
          {
            key: "cash",
            label: "Cash",
            cell: (row) => formatMoney(row.cash_cents),
          },
          {
            key: "variance",
            label: "Variance",
            cell: (row) => formatMoney(row.variance_cents),
          },
          ...(actor.permissions.includes("cash_record")
            ? [
                {
                  key: "action",
                  label: "Cash entry",
                  cell: (row: PaymentsHesabu) => (
                    <Button
                      className="ghost compact"
                      disabled={!operatingDay}
                      onClick={() => setSelected(row)}
                    >
                      Record cash
                    </Button>
                  ),
                },
              ]
            : []),
        ]}
      />
      <Panel>
        <Notice>
          Expected takings are an estimate. Review cash and unmatched payments before following up
          on a shortfall.
        </Notice>
      </Panel>
      <Records
        title="Unmatched M-Pesa payments"
        search={false}
        load={unmatched}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "ref",
            label: "Reference",
            cell: (row) => <strong>{row.trans_id}</strong>,
          },
          {
            key: "amount",
            label: "Amount",
            cell: (row) => formatMoney(row.amount_cents),
          },
          {
            key: "payer",
            label: "Payer",
            cell: (row) => row.payer_masked ?? "Not available",
          },
          {
            key: "reason",
            label: "Reason",
            cell: (row) => row.reason?.replaceAll("_", " ") ?? "Awaiting matching",
          },
        ]}
      />
      {selected && operatingDay ? (
        <CashEntry row={selected} day={operatingDay} services={services} onClose={close} />
      ) : null}
    </>
  );
}
