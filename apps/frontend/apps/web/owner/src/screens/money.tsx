"use client";

import { can } from "@rada/access";
import { ApiError } from "@rada/api-client";
import type { HesabuRowOut, ListParams, Me, PaymentOut } from "@rada/contracts";
import { formatMoney, formatTime, parseMoney } from "@rada/format";
import {
  type AssignPayment,
  CASH_DAYS_BACK,
  createHesabuReader,
  type RecordCash,
  takesCash,
} from "@rada/payments";
import { tripCovering, tripEnd } from "@rada/trips";
import { Button, Notice, PageTitle, Spinner } from "@rada/ui-web";
import { DayBar, ErrorNotice, Modal, Records, useMutation, useResource } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { useDays } from "./use-days";

function CashEntry({
  row,
  day,
  services,
  onClose,
}: {
  row: HesabuRowOut;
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
        <div className="loading-area">
          <Spinner />
        </div>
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

/** A refusal after which this payment can't be assigned from the open modal: the list must be read again. */
function needsFreshList(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.outcome === "unknown" ||
      error.code === "payment_state" ||
      error.code === "payment_not_found")
  );
}

function AssignToTrip({
  payment,
  services,
  onClose,
}: {
  payment: PaymentOut;
  services: OwnerServices;
  onClose: (changed: boolean) => void;
}) {
  const [tripId, setTripId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [invalid, setInvalid] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const loadTrips = useCallback(
    async (params: ListParams, signal: AbortSignal) => {
      const page = await services.trips.list(
        payment.operating_day,
        payment.vehicle_id ? { ...params, vehicleId: payment.vehicle_id } : params,
        signal,
      );
      const covering = tripCovering(page.items, payment.trans_time);
      setTripId((current) => current ?? covering?.id ?? null);

      return page;
    },
    [services, payment.operating_day, payment.vehicle_id, payment.trans_time],
  );
  const mutation = useMutation(
    useCallback((input: AssignPayment) => services.paymentCommands.assign(input), [services]),
  );
  const stale = needsFreshList(mutation.error);
  const close = () => {
    if (mutation.pending) {
      return;
    }
    if (stale) {
      onClose(true);
    } else if (reason.trim()) {
      setConfirmDiscard(true);
    } else {
      onClose(false);
    }
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const stated = reason.trim();
    if (!tripId || !stated) {
      setInvalid(true);

      return;
    }
    const result = await mutation.run({ paymentId: payment.id, tripId, reason: stated });
    if (result.ok) {
      onClose(true);
    }
  };

  return (
    <Modal title={`Assign ${payment.trans_id} to a trip`} onClose={close} wide>
      {confirmDiscard ? (
        <Notice>
          <p>Discard this assignment? The payment stays unmatched.</p>
          <div className="form-actions">
            <Button onClick={() => setConfirmDiscard(false)}>Keep editing</Button>
            <Button className="danger" onClick={() => onClose(false)}>
              Discard
            </Button>
          </div>
        </Notice>
      ) : null}
      <p>
        {formatMoney(payment.amount_cents)} paid at{" "}
        <strong>{formatTime(payment.trans_time)}</strong> on operating day{" "}
        <strong>{payment.operating_day}</strong>
        {payment.plate ? ` to ${payment.plate}` : ""}. Choose the trip the payer was on.
      </p>
      <Records
        title={payment.plate ? `Trips of ${payment.plate}` : "Trips that day"}
        paging="keyset"
        pageSize={100}
        search={false}
        load={loadTrips}
        rowKey={(row) => row.id}
        columns={[
          {
            key: "choose",
            label: "Choose",
            cell: (row) => (
              <input
                type="radio"
                name="assign-trip"
                checked={tripId === row.id}
                disabled={mutation.pending || stale}
                aria-label={`${row.plate}, departed ${formatTime(row.started_at)}`}
                onChange={() => {
                  setTripId(row.id);
                  setInvalid(false);
                  mutation.reset();
                }}
              />
            ),
          },
          { key: "plate", label: "Vehicle", cell: (row) => row.plate },
          { key: "departed", label: "Departed", cell: (row) => formatTime(row.started_at) },
          {
            key: "arrived",
            label: "Arrived",
            cell: (row) => (row.ended_at ? formatTime(row.ended_at) : "Still on the road"),
          },
          {
            key: "journey",
            label: "Journey",
            cell: (row) => `${row.start_zone ?? "Unknown start"} → ${tripEnd(row)}`,
          },
        ]}
      />
      <form noValidate onSubmit={(event) => void submit(event)}>
        <label>
          Reason
          <textarea
            required
            maxLength={200}
            value={reason}
            disabled={stale}
            placeholder="For example: the conductor confirmed the payer was on this trip"
            onChange={(event) => {
              setReason(event.target.value);
              setInvalid(false);
            }}
          />
        </label>
        <Notice>
          The payment is recorded as assigned by you, with this reason, and is kept apart from
          payments Rada matched itself. It can't be moved again from here.
        </Notice>
        {invalid ? <Notice tone="error">Choose a trip and give a reason.</Notice> : null}
        {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
        <div className="form-actions">
          <Button className="ghost" onClick={close}>
            {stale ? "Reload payments" : "Cancel"}
          </Button>
          <Button type="submit" disabled={mutation.pending || stale}>
            {mutation.pending ? "Assigning…" : "Assign to trip"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export default function Money({ services, actor }: { services: OwnerServices; actor: Me }) {
  const [selected, setSelected] = useState<HesabuRowOut | null>(null);
  const [assigning, setAssigning] = useState<PaymentOut | null>(null);
  const [revision, setRevision] = useState(0);
  const [operatingDay, setOperatingDay] = useState<string | null>(null);
  const { day, span, bounds, choose, isToday } = useDays(services, "payments");
  const read = useMemo(
    () => createHesabuReader(services.payments, isToday ? undefined : day),
    [services, isToday, day],
  );
  const mayRecord = can(actor, "cash_record");
  const tooOld = !takesCash(day, bounds.today);
  const load = useCallback(
    async (params: ListParams, signal: AbortSignal) => {
      void revision;
      const page = await read(params, signal);
      setOperatingDay(page.day);

      return page;
    },
    [read, revision],
  );
  const unmatched = useCallback(
    (params: ListParams, signal: AbortSignal) => services.unmatched.list(params, signal),
    [services],
  );
  const close = () => {
    setSelected(null);
    setRevision((value) => value + 1);
  };
  const closeAssign = (changed: boolean) => {
    setAssigning(null);
    if (changed) {
      setRevision((value) => value + 1);
    }
  };

  return (
    <>
      <PageTitle
        eyebrow="HESABU"
        title="Every shilling in view."
        description={`Compare expected takings, matched M-Pesa and recorded cash for ${
          operatingDay ? `operating day ${operatingDay}` : "the current operating day"
        }.`}
      >
        <DayBar span={span} bounds={bounds} onChange={choose} />
      </PageTitle>
      {mayRecord && tooOld ? (
        <Notice>Cash can be recorded for the last {CASH_DAYS_BACK} days only.</Notice>
      ) : null}
      <Records
        title="Vehicle takings"
        paging="numbered"
        refresh
        searchMaxLength={16}
        searchPlaceholder="Plate…"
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
          ...(mayRecord && !tooOld
            ? [
                {
                  key: "action",
                  label: "Cash entry",
                  cell: (row: HesabuRowOut) => (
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
      <Notice>
        Expected takings are an estimate. Review cash and unmatched payments before following up on
        a shortfall.
      </Notice>
      {can(actor, "payments_assign") ? (
        <Records
          title="Unmatched M-Pesa payments"
          paging="numbered"
          refresh
          searchMaxLength={32}
          searchPlaceholder="M-Pesa code, reference or plate…"
          load={unmatched}
          revision={revision}
          rowKey={(row) => row.id}
          columns={[
            {
              key: "ref",
              label: "Reference",
              cell: (row) => <strong>{row.trans_id}</strong>,
            },
            {
              key: "time",
              label: "Paid",
              cell: (row) => `${row.operating_day} · ${formatTime(row.trans_time)}`,
            },
            {
              key: "vehicle",
              label: "Vehicle",
              cell: (row) => row.plate ?? "Not identified",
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
            {
              key: "action",
              label: "Trip",
              cell: (row) => (
                <Button className="ghost compact" onClick={() => setAssigning(row)}>
                  Assign to trip
                </Button>
              ),
            },
          ]}
        />
      ) : null}
      {selected && operatingDay ? (
        <CashEntry row={selected} day={operatingDay} services={services} onClose={close} />
      ) : null}
      {assigning ? (
        <AssignToTrip payment={assigning} services={services} onClose={closeAssign} />
      ) : null}
    </>
  );
}
