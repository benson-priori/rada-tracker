"use client";

import {
  TrackerInSchema,
  type VehicleCreateIn,
  VehicleCreateInSchema,
  type VehicleOut,
} from "@rada/contracts";
import { Button, Notice, Panel } from "@rada/ui-web";
import { ErrorNotice, Modal, useMutation } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { SmsStepUp, stepUpRequired, textingCode } from "./sms-step-up";

/** The plate goes as typed; the API checks it and stores it in its canonical form. */
export function AddVehicle({
  services,
  onAdded,
  onClose,
}: {
  services: OwnerServices;
  onAdded: (vehicle: VehicleOut) => void;
  onClose: () => void;
}) {
  const [plate, setPlate] = useState("");
  const [model, setModel] = useState("");
  const [tried, setTried] = useState(false);
  const create = useMutation(
    useCallback((input: VehicleCreateIn) => services.vehicleEditor.create(input), [services]),
  );
  const parsed = VehicleCreateInSchema.safeParse({
    plate: plate.trim(),
    model: model.trim() || null,
  });
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    if (!parsed.success) {
      return;
    }
    const result = await create.run(parsed.data);
    if (result.ok) {
      onAdded(result.value);
    }
  };

  return (
    <Modal title="Add a vehicle" onClose={onClose} closeDisabled={create.pending}>
      <form noValidate onSubmit={(event) => void submit(event)}>
        <label>
          Vehicle plate (like KDM 295M)
          <input
            required
            maxLength={12}
            autoCapitalize="characters"
            autoComplete="off"
            value={plate}
            aria-invalid={tried && !parsed.success}
            onChange={(event) => setPlate(event.target.value)}
          />
        </label>
        <label>
          Model (optional)
          <input maxLength={60} value={model} onChange={(event) => setModel(event.target.value)} />
        </label>
        {tried && !parsed.success ? (
          <Notice tone="error">Enter the plate like KDM 295M.</Notice>
        ) : null}
        {create.error ? <ErrorNotice error={create.error} /> : null}
        <Notice>The vehicle starts with no tracker. You can link one next.</Notice>
        <div className="form-actions">
          <Button className="ghost" disabled={create.pending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.pending}>
            {create.pending ? "Adding…" : "Add vehicle"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** Linking, replacing or unlinking a tracker takes effect now, so each is confirmed and needs a texted code. */
export function TrackerLink({
  services,
  vehicle,
  onChanged,
}: {
  services: OwnerServices;
  vehicle: VehicleOut;
  onChanged: (vehicle: VehicleOut) => void;
}) {
  const [imei, setImei] = useState("");
  const [tried, setTried] = useState(false);
  const [confirming, setConfirming] = useState<"link" | "unlink" | null>(null);
  const mutation = useMutation(
    useMemo(
      () =>
        textingCode(services, (next: string | null) =>
          next
            ? services.vehicleEditor.linkTracker(vehicle.id, next)
            : services.vehicleEditor.unlinkTracker(vehicle.id),
        ),
      [services, vehicle.id],
    ),
  );
  const typed = imei.replace(/\s/g, "");
  const valid = TrackerInSchema.safeParse({ imei: typed }).success;
  const current = vehicle.current_imei;
  const target = confirming === "link" ? typed : null;
  const cancel = () => {
    mutation.reset();
    setConfirming(null);
  };
  const run = async () => {
    const result = await mutation.run(target);
    if (result.ok) {
      setConfirming(null);
      setImei("");
      setTried(false);
      onChanged(result.value);
    }
  };
  const review = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    if (valid) {
      setConfirming("link");
    }
  };

  return (
    <Panel aria-label="Tracker">
      <div className="panel-section">
        <div className="section-heading">
          <div>
            <h3>Tracker</h3>
            <p>
              {current
                ? "Replace or unlink the tracker on this vehicle."
                : "Link the tracker fitted to this vehicle."}
            </p>
          </div>
        </div>
        {stepUpRequired(mutation.error) ? (
          <SmsStepUp services={services} onVerified={() => void run()} onCancel={cancel} />
        ) : confirming ? (
          <>
            <Notice tone="warning">
              {confirming === "unlink"
                ? `From now ${vehicle.plate} is not tracked: it leaves the live map and records no trips until a tracker is linked.`
                : current
                  ? `From now tracker ${typed} replaces ${current} on ${vehicle.plate}.`
                  : `From now tracker ${typed} tracks ${vehicle.plate}.`}{" "}
              You may be asked for a code we text to your phone.
            </Notice>
            {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
            <div className="form-actions">
              <Button className="ghost" disabled={mutation.pending} onClick={cancel}>
                Cancel
              </Button>
              <Button disabled={mutation.pending} onClick={() => void run()}>
                {mutation.pending
                  ? "Saving…"
                  : confirming === "unlink"
                    ? "Confirm unlink"
                    : current
                      ? "Confirm replace"
                      : "Confirm link"}
              </Button>
            </div>
          </>
        ) : (
          <form className="stack" noValidate onSubmit={review}>
            <label>
              {current ? "IMEI of the replacement tracker" : "Tracker IMEI"}
              <small>The 15 digits on the tracker&apos;s label.</small>
              <input
                inputMode="numeric"
                autoComplete="off"
                maxLength={19}
                value={imei}
                aria-invalid={tried && !valid}
                onChange={(event) => setImei(event.target.value)}
              />
            </label>
            {tried && !valid ? (
              <Notice tone="error">Enter the 15 digits of the IMEI.</Notice>
            ) : null}
            <div className="form-actions">
              {current ? (
                <Button className="ghost" onClick={() => setConfirming("unlink")}>
                  Unlink tracker
                </Button>
              ) : null}
              <Button type="submit">{current ? "Replace tracker" : "Link tracker"}</Button>
            </div>
          </form>
        )}
      </div>
    </Panel>
  );
}
