"use client";

import { can } from "@rada/access";
import { ApiError } from "@rada/api-client";
import {
  isOperationAvailable,
  type Me,
  type ZoneDraftOut,
  type ZoneDraftSetOut,
  type ZoneIn,
  ZoneInSchema,
  type ZoneOut,
  type ZoneSetOut,
} from "@rada/contracts";
import { formatDate } from "@rada/format";
import { Button, Notice, PageTitle, Panel } from "@rada/ui-web";
import {
  DataTable,
  ErrorNotice,
  LiveMap,
  type MapZone,
  Modal,
  useMutation,
  useResource,
} from "@rada/ui-web/client";
import { type FormEvent, useCallback, useMemo, useState } from "react";

import type { OwnerServices } from "../services";
import { SmsStepUp, stepUpRequired, textingCode } from "./sms-step-up";

interface ZoneDraftForm {
  id: string | null;
  name: string;
  lat: string;
  lon: string;
  radius: string;
  main: boolean;
}

const BLANK: ZoneDraftForm = { id: null, name: "", lat: "", lon: "", radius: "150", main: false };
const NO_ZONES: readonly ZoneOut[] = [];
const FIELD_HELP: Record<string, string> = {
  name: "Enter a name of 1 to 60 characters.",
  lat: "Latitude is a number from -90 to 90.",
  lon: "Longitude is a number from -180 to 180.",
  radius_m: "Radius is a whole number of metres from 20 to 20000.",
};

const number = (text: string) => (text.trim() === "" ? Number.NaN : Number(text));

function parseZone(form: ZoneDraftForm) {
  return ZoneInSchema.safeParse({
    name: form.name.trim(),
    lat: number(form.lat),
    lon: number(form.lon),
    radius_m: number(form.radius),
    main: form.main,
  });
}

function formOf(zone: ZoneOut): ZoneDraftForm {
  return {
    id: zone.id,
    name: zone.name,
    lat: String(zone.lat),
    lon: String(zone.lon),
    radius: String(zone.radius_m),
    main: zone.main,
  };
}

const coordinates = (zone: ZoneOut) => `${zone.lat.toFixed(5)}, ${zone.lon.toFixed(5)}`;

function ZoneTable({
  zones,
  onEdit,
}: {
  zones: readonly ZoneOut[];
  onEdit?: ((zone: ZoneOut) => void) | undefined;
}) {
  return (
    <DataTable
      rows={zones}
      rowKey={(row) => row.id}
      columns={[
        {
          key: "name",
          label: "Place",
          cell: (row) =>
            onEdit ? (
              <button type="button" className="text-button" onClick={() => onEdit(row)}>
                {row.name}
              </button>
            ) : (
              <strong>{row.name}</strong>
            ),
        },
        { key: "main", label: "Use", cell: (row) => (row.main ? "Terminus" : "Zone") },
        { key: "radius", label: "Radius", cell: (row) => `${row.radius_m} m` },
        { key: "coordinates", label: "Coordinates", cell: coordinates },
      ]}
    />
  );
}

function ZoneForm({
  services,
  value,
  onChange,
  onDraft,
  onClose,
}: {
  services: OwnerServices;
  value: ZoneDraftForm;
  onChange: (value: ZoneDraftForm) => void;
  onDraft: (draft: ZoneDraftOut) => void;
  onClose: () => void;
}) {
  const [tried, setTried] = useState(false);
  const save = useMutation(
    useCallback(
      async ({ id, input }: { id: string | null; input: ZoneIn }) => {
        await (id ? services.zoneEditor.replace(id, input) : services.zoneEditor.add(input));

        return services.zoneEditor.draft();
      },
      [services],
    ),
  );
  const remove = useMutation(
    useCallback(
      async (id: string) => {
        await services.zoneEditor.remove(id);

        return services.zoneEditor.draft();
      },
      [services],
    ),
  );
  const parsed = parseZone(value);
  const problems = parsed.success
    ? []
    : [...new Set(parsed.error.issues.map((issue) => String(issue.path[0])))];
  const pending = save.pending || remove.pending;
  const id = value.id;
  const done = (result: { ok: true; value: ZoneDraftOut } | { ok: false }) => {
    if (result.ok) {
      onDraft(result.value);
      onClose();
    }
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setTried(true);
    if (parsed.success) {
      done(await save.run({ id, input: parsed.data }));
    }
  };
  const field = (key: "name" | "lat" | "lon" | "radius") => (text: string) =>
    onChange({ ...value, [key]: text });
  const invalid = (key: string) => tried && problems.includes(key);

  return (
    <form
      className="panel-body stack"
      noValidate
      onSubmit={(event) => void submit(event)}
      aria-label="Zone"
    >
      <h3>{id ? "Edit zone" : "New zone"}</h3>
      <label>
        Name
        <input
          maxLength={60}
          required
          value={value.name}
          aria-invalid={invalid("name")}
          onChange={(event) => field("name")(event.target.value)}
        />
      </label>
      <div className="two-columns">
        <label>
          Latitude
          <input
            inputMode="decimal"
            value={value.lat}
            aria-invalid={invalid("lat")}
            onChange={(event) => field("lat")(event.target.value)}
          />
        </label>
        <label>
          Longitude
          <input
            inputMode="decimal"
            value={value.lon}
            aria-invalid={invalid("lon")}
            onChange={(event) => field("lon")(event.target.value)}
          />
        </label>
      </div>
      <label>
        Radius in metres
        <input
          type="number"
          min={20}
          max={20000}
          step={10}
          value={value.radius}
          aria-invalid={invalid("radius_m")}
          onChange={(event) => field("radius")(event.target.value)}
        />
      </label>
      <label>
        <input
          type="checkbox"
          checked={value.main}
          onChange={(event) => onChange({ ...value, main: event.target.checked })}
        />
        Terminus
      </label>
      <small className="muted">A trip is complete when the vehicle arrives at any terminus.</small>
      {tried && problems.length ? (
        <Notice tone="error">
          {problems.map((key) => FIELD_HELP[key] ?? `Check ${key}.`).join(" ")}
        </Notice>
      ) : null}
      {save.error ? <ErrorNotice error={save.error} /> : null}
      {remove.error ? <ErrorNotice error={remove.error} /> : null}
      <div className="form-actions">
        <Button className="ghost" disabled={pending} onClick={onClose}>
          Cancel
        </Button>
        {id ? (
          <Button
            className="ghost"
            disabled={pending}
            onClick={() => void remove.run(id).then(done)}
          >
            {remove.pending ? "Deleting…" : "Delete from draft"}
          </Button>
        ) : null}
        <Button type="submit" disabled={pending}>
          {save.pending ? "Saving…" : id ? "Save zone" : "Add zone"}
        </Button>
      </div>
    </form>
  );
}

function PublishDialog({
  services,
  draft,
  zones,
  version,
  onPublished,
  onStale,
  onClose,
}: {
  services: OwnerServices;
  draft: ZoneDraftSetOut;
  zones: readonly ZoneOut[];
  version: number;
  onPublished: (published: ZoneSetOut) => void;
  onStale: () => Promise<void>;
  onClose: () => void;
}) {
  const publish = useMutation(
    useMemo(
      () =>
        textingCode(services, async () => {
          try {
            return await services.zoneEditor.publish(draft.tag);
          } catch (error) {
            if (error instanceof ApiError && error.code === "draft_changed") {
              await onStale();
            }
            throw error;
          }
        }),
      [services, draft.tag, onStale],
    ),
  );
  const confirm = async () => {
    const result = await publish.run(undefined);
    if (result.ok) {
      onPublished(result.value);
    }
  };
  const termini = zones.filter((zone) => zone.main);

  return (
    <Modal title={`Publish version ${version}`} onClose={onClose} closeDisabled={publish.pending}>
      {stepUpRequired(publish.error) ? (
        <SmsStepUp services={services} onVerified={() => void confirm()} onCancel={onClose} />
      ) : (
        <>
          <Notice tone="warning">
            These {zones.length} zones become version {version}. From now on, trips are recognised
            against them and the live map names them.
          </Notice>
          {termini.length ? (
            <p>Termini: {termini.map((zone) => zone.name).join(", ")}.</p>
          ) : (
            <Notice tone="error">Mark at least one zone as a terminus.</Notice>
          )}
          {publish.error ? <ErrorNotice error={publish.error} /> : null}
          <div className="form-actions">
            <Button className="ghost" disabled={publish.pending} onClick={onClose}>
              Cancel
            </Button>
            <Button
              disabled={publish.pending || termini.length === 0}
              onClick={() => void confirm()}
            >
              {publish.pending ? "Publishing…" : `Publish version ${version}`}
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}

/** Editing shows only with `zones_edit`; the API checks it again, and asks for an emailed code before a publish. */
export function ZonesScreen({
  services,
  actor,
  demo = false,
}: {
  services: OwnerServices;
  actor: Me;
  demo?: boolean;
}) {
  const canEdit = can(actor, "zones_edit") && (demo || isOperationAvailable("zoneDraft"));
  const mapAvailable = demo || isOperationAvailable("liveMap");
  const published = useResource(
    useCallback((signal: AbortSignal) => services.positions.zones(signal), [services]),
  );
  const mapStyle = useResource(
    useCallback(
      (signal: AbortSignal) =>
        mapAvailable ? services.positions.mapStyle(signal) : Promise.resolve(null),
      [services, mapAvailable],
    ),
  );
  const loaded = useResource(
    useCallback(
      (signal: AbortSignal) =>
        canEdit ? services.zoneEditor.draft(signal) : Promise.resolve(null),
      [services, canEdit],
    ),
  );
  const [fresh, setFresh] = useState<ZoneDraftOut | null>(null);
  const [form, setForm] = useState<ZoneDraftForm | null>(null);
  const [publishing, setPublishing] = useState(false);
  const [live, setLive] = useState<ZoneSetOut | null>(null);
  const draft = fresh ?? loaded.data;
  const draftSet = draft?.zone_set ?? null;
  const draftZones = draft?.items ?? NO_ZONES;
  const publishedSet = published.data?.zone_set ?? null;
  const open = useMutation(useCallback(() => services.zoneEditor.open(), [services]));
  const startEditing = async () => {
    const result = await open.run(undefined);
    if (result.ok) {
      setFresh(result.value);
      setLive(null);
      setPublishing(false);
    }
  };
  const reloadPublished = published.reload;
  const reloadDraft = useCallback(async () => {
    setFresh(await services.zoneEditor.draft());
    reloadPublished();
  }, [services, reloadPublished]);
  const onPick = useCallback(({ lat, lon }: { lat: number; lon: number }) => {
    setForm((current) => ({ ...(current ?? BLANK), lat: lat.toFixed(6), lon: lon.toFixed(6) }));
  }, []);
  const onSelectZone = useCallback(
    (zoneId: string) => {
      const zone = draftZones.find((item) => item.id === zoneId);
      if (zone) {
        setForm((current) => (current?.id === zoneId ? current : formOf(zone)));
      }
    },
    [draftZones],
  );
  const shownDraft = useMemo<readonly MapZone[]>(() => {
    const preview = form ? parseZone(form) : null;
    if (!preview?.success) {
      return draftZones;
    }

    return [
      ...draftZones.filter((zone) => zone.id !== form?.id),
      { ...preview.data, ...(form?.id ? { id: form.id } : {}) },
    ];
  }, [draftZones, form]);
  const nextVersion = (publishedSet?.version ?? 0) + 1;
  const mapFallback = (
    <Notice>
      The map could not be shown. The zones are listed below
      {draftSet ? ", and you can type a position into the form" : ""}.
    </Notice>
  );

  return (
    <>
      <PageTitle
        eyebrow="DESTINATIONS & AREAS"
        title="Places your fleet serves."
        description={
          publishedSet
            ? `Zones used to recognise trips. Version ${publishedSet.version}, published ${formatDate(publishedSet.published_at)}.`
            : "Zones used to recognise trips. None are published yet."
        }
      >
        {canEdit && draft && !draftSet ? (
          <Button disabled={open.pending} onClick={() => void startEditing()}>
            {open.pending ? "Opening…" : "Edit zones"}
          </Button>
        ) : null}
        {draftSet ? <Button onClick={() => setPublishing(true)}>Publish draft</Button> : null}
      </PageTitle>
      {live ? (
        <Notice>
          Version {live.version} is live with {live.zones} zones. New trips use it from now on.
        </Notice>
      ) : null}
      {open.error ? <ErrorNotice error={open.error} /> : null}
      {loaded.error ? <ErrorNotice error={loaded.error} retry={loaded.reload} /> : null}
      <div className="dashboard-grid">
        <Panel>
          <div className="panel-heading">
            <div>
              <h3>Map</h3>
              <span>
                {draftSet
                  ? "Click the map to place a zone, or click a dashed zone to edit it."
                  : "Published zones. Termini have a thicker outline."}
              </span>
            </div>
          </div>
          {mapStyle.data ? (
            <LiveMap
              styleUrl={mapStyle.data.style_url}
              label="Map of your fleet's zones"
              zones={published.data?.items}
              draftZones={draftSet ? shownDraft : undefined}
              selectedZoneId={form?.id ?? null}
              onPick={draftSet ? onPick : undefined}
              onSelectZone={draftSet ? onSelectZone : undefined}
              fallback={mapFallback}
            />
          ) : mapStyle.loading ? (
            <div className="live-map" aria-busy="true" />
          ) : (
            mapFallback
          )}
        </Panel>
        {draftSet ? (
          <Panel>
            {form ? (
              <ZoneForm
                key={form.id ?? "new"}
                services={services}
                value={form}
                onChange={setForm}
                onDraft={setFresh}
                onClose={() => setForm(null)}
              />
            ) : (
              <div className="panel-body stack">
                <p>
                  The draft has {draftSet.zones} zones. Changes stay in the draft until you publish
                  them.
                </p>
                <Button className="ghost" onClick={() => setForm(BLANK)}>
                  Add a zone
                </Button>
              </div>
            )}
          </Panel>
        ) : null}
      </div>
      {draftSet ? (
        <Panel>
          <div className="panel-heading">
            <div>
              <h3>Draft</h3>
              <span>Started {formatDate(draftSet.created_at)}</span>
            </div>
          </div>
          <ZoneTable zones={draftZones} onEdit={(zone) => setForm(formOf(zone))} />
        </Panel>
      ) : null}
      <Panel>
        <div className="panel-heading">
          <div>
            <h3>Published zones</h3>
            <span>
              {publishedSet ? `Version ${publishedSet.version}` : "Nothing published yet"}
            </span>
          </div>
        </div>
        {published.error ? (
          <ErrorNotice error={published.error} retry={published.reload} />
        ) : (
          <ZoneTable zones={published.data?.items ?? NO_ZONES} />
        )}
      </Panel>
      {publishing && draftSet ? (
        <PublishDialog
          services={services}
          draft={draftSet}
          zones={draftZones}
          version={nextVersion}
          onStale={reloadDraft}
          onClose={() => setPublishing(false)}
          onPublished={(set) => {
            setPublishing(false);
            setForm(null);
            setFresh({ zone_set: null, items: [] });
            setLive(set);
            published.reload();
          }}
        />
      ) : null}
    </>
  );
}

export default ZonesScreen;
