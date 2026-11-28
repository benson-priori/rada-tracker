"use client";

import type { MemberOut, VehicleOut } from "@rada/contracts";
import {
  vehicleMemberIds,
  type VehicleMemberPicker,
  vehicleMemberPicker,
  vehicleMembersChanged,
} from "@rada/tenancy";
import { Button, DetailList, Notice, Panel, Spinner } from "@rada/ui-web";
import { ErrorNotice, useMutation, useResource } from "@rada/ui-web/client";
import { useCallback, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { SmsStepUp, stepUpRequired, textingCode } from "./sms-step-up";

const everyVehicleLine = (members: readonly MemberOut[]) =>
  `${members.map((member) => member.name ?? "Account member").join(", ")} ${
    members.length === 1 ? "sees" : "see"
  } every vehicle. This list does not change that.`;

function VehicleMembers({
  vehicle,
  picker,
  services,
  onSaved,
}: {
  vehicle: VehicleOut;
  picker: VehicleMemberPicker;
  services: OwnerServices;
  onSaved: () => void;
}) {
  const [chosen, setChosen] = useState<readonly string[] | null>(null);
  const ticked =
    chosen ?? picker.choices.filter((choice) => choice.belongs).map((choice) => choice.userId);
  const mutation = useMutation(
    useMemo(
      () =>
        textingCode(services, (userIds: readonly string[]) =>
          services.members.setVehicleMembers(vehicle.id, userIds),
        ),
      [services, vehicle.id],
    ),
  );
  const save = async () => {
    const result = await mutation.run(vehicleMemberIds(picker, ticked));
    if (result.ok) {
      setChosen(null);
      onSaved();
    }
  };
  const toggle = (userId: string) =>
    setChosen(
      ticked.includes(userId) ? ticked.filter((value) => value !== userId) : [...ticked, userId],
    );

  if (stepUpRequired(mutation.error)) {
    return (
      <SmsStepUp
        services={services}
        onVerified={() => void save()}
        onCancel={() => mutation.reset()}
      />
    );
  }

  return (
    <>
      {picker.everyVehicle.length ? (
        <>
          <DetailList
            items={picker.everyVehicle.map((member) => ({
              label: member.name ?? "Account member",
              value: "All vehicles",
            }))}
          />
          <Notice>{everyVehicleLine(picker.everyVehicle)}</Notice>
        </>
      ) : null}
      {picker.choices.length ? (
        <fieldset className="choice-group" disabled={mutation.pending}>
          <legend>Who {vehicle.plate} belongs to</legend>
          {picker.choices.map((choice) => (
            <label key={choice.userId}>
              <input
                type="checkbox"
                checked={ticked.includes(choice.userId)}
                onChange={() => toggle(choice.userId)}
              />
              {choice.name} · {choice.role}
            </label>
          ))}
        </fieldset>
      ) : (
        <p className="muted">
          Everyone on this account sees every vehicle, so there is nothing to choose here.
        </p>
      )}
      {mutation.error ? <ErrorNotice error={mutation.error} /> : null}
      {picker.choices.length ? (
        <div className="form-actions">
          <Button
            disabled={mutation.pending || !vehicleMembersChanged(picker, ticked)}
            onClick={() => void save()}
          >
            {mutation.pending ? "Saving…" : `Save who ${vehicle.plate} belongs to`}
          </Button>
        </div>
      ) : null}
    </>
  );
}

/** A member with no vehicle list sees every vehicle: this screen shows them and never takes that away. */
export function VehicleMembersPanel({
  services,
  revision,
  onSaved,
}: {
  services: OwnerServices;
  revision: number;
  onSaved: () => void;
}) {
  const [vehicleId, setVehicleId] = useState("");
  const vehicles = useResource(
    useCallback((signal: AbortSignal) => services.fleet.list({ limit: 100 }, signal), [services]),
  );
  const members = useResource(
    useCallback(
      (signal: AbortSignal) => {
        void revision;

        return services.members.list({}, signal);
      },
      [services, revision],
    ),
  );
  const vehicle = vehicles.data?.items.find((item) => item.id === vehicleId);
  const rows = members.data?.items;
  const picker = useMemo(
    () => (vehicle && rows ? vehicleMemberPicker(rows, vehicle.plate) : null),
    [rows, vehicle],
  );

  return (
    <Panel>
      <div className="panel-heading">
        <div>
          <h2>Vehicle access by vehicle</h2>
          <span>Choose a vehicle, then tick the people it belongs to</span>
        </div>
      </div>
      {vehicles.error ? <ErrorNotice error={vehicles.error} retry={vehicles.reload} /> : null}
      {members.error ? <ErrorNotice error={members.error} retry={members.reload} /> : null}
      {vehicles.loading || members.loading ? <Spinner label="Loading vehicles" /> : null}
      <label>
        Vehicle
        <select value={vehicleId} onChange={(event) => setVehicleId(event.target.value)}>
          <option value="">Choose a vehicle</option>
          {vehicles.data?.items.map((item) => (
            <option key={item.id} value={item.id}>
              {item.plate}
            </option>
          ))}
        </select>
      </label>
      {vehicle && picker ? (
        <VehicleMembers
          key={vehicle.id}
          vehicle={vehicle}
          picker={picker}
          services={services}
          onSaved={() => {
            members.reload();
            onSaved();
          }}
        />
      ) : null}
    </Panel>
  );
}
