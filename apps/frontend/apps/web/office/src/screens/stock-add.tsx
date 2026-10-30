"use client";

import { type StockIn, StockInSchema, type TrackerOut } from "@rada/contracts";
import { Button, Notice } from "@rada/ui-web";
import { ErrorNotice, Modal, useMutation } from "@rada/ui-web/client";
import { type FormEvent, useCallback, useId, useState } from "react";

import type { OfficeServices } from "../services";

const MODELS = ["FMB140", "FMB150"];

export function StockAdd({
  services,
  onAdded,
  onClose,
}: {
  services: OfficeServices;
  onAdded: (tracker: TrackerOut) => void;
  onClose: () => void;
}) {
  const models = useId();
  const [imei, setImei] = useState("");
  const [model, setModel] = useState("");
  const [iccid, setIccid] = useState("");
  const [plate, setPlate] = useState("");
  const [invalid, setInvalid] = useState(false);
  const mutation = useMutation(
    useCallback((input: StockIn) => services.deviceCommands.addToStock(input), [services]),
  );
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsed = StockInSchema.safeParse({
      imei: imei.trim(),
      model: model.trim(),
      sim_iccid: iccid.trim() || null,
      plate: plate.trim() || null,
    });
    if (!parsed.success) {
      setInvalid(true);

      return;
    }
    const result = await mutation.run(parsed.data);
    if (result.ok) {
      onAdded(result.value);
    }
  };

  return (
    <Modal title="Add a tracker to stock" onClose={onClose} closeDisabled={mutation.pending}>
      <form noValidate onSubmit={(event) => void submit(event)}>
        <label>
          IMEI
          <input
            inputMode="numeric"
            required
            maxLength={15}
            value={imei}
            onChange={(event) => {
              setImei(event.target.value);
              setInvalid(false);
            }}
          />
        </label>
        <label>
          Model
          <input
            required
            maxLength={32}
            list={models}
            value={model}
            onChange={(event) => {
              setModel(event.target.value);
              setInvalid(false);
            }}
          />
          <datalist id={models}>
            {MODELS.map((value) => (
              <option key={value} value={value} />
            ))}
          </datalist>
        </label>
        <label>
          SIM ICCID (optional)
          <input
            inputMode="numeric"
            maxLength={22}
            value={iccid}
            onChange={(event) => {
              setIccid(event.target.value);
              setInvalid(false);
            }}
          />
        </label>
        <label>
          Vehicle plate (optional, like KDM 295M)
          <input
            maxLength={12}
            value={plate}
            onChange={(event) => {
              setPlate(event.target.value);
              setInvalid(false);
            }}
          />
        </label>
        <Notice>
          If this IMEI is already in stock, its model is replaced and a SIM or plate left blank
          keeps its recorded value. A tracker that is already fitted can&apos;t be changed here.
        </Notice>
        {invalid ? (
          <Notice tone="error">
            Enter the 15-digit IMEI and a model. A SIM ICCID has 18 to 22 digits, and a plate looks
            like KDM 295M.
          </Notice>
        ) : null}
        {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
        <div className="form-actions">
          <Button className="ghost" onClick={onClose} disabled={mutation.pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={mutation.pending}>
            {mutation.pending ? "Saving…" : "Add to stock"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
