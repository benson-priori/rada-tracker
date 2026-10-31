-- The legacy history import (the user, 2026-10-31: bring everything since each tracker was installed into Rada, to
-- prove nothing was lost). A super runs it from radactl as a staff action of its own, legacy_import, and every call
-- writes one audit row under that super's id.
-- positions.source tells imported rows from the ones the listener stored. The default stays, because
-- telemetry.ingest_batch relies on it.
-- trips.history_spans is the stretch of each vehicle's history that came before Rada served it, [from_at, until): its
-- trips are written by the bounded replay (trips.history_apply), never by the live engine, and trips.is_history keeps
-- them out of expected takings and the payment alerts. It carries no tenant, like fleet.place_cache, and no role reads
-- it directly.
alter table telemetry.positions
    add column source text not null default 'native' check (source in ('native', 'legacy'));

insert into identity.permission_matrix(kind, role, perm) values ('staff', 'super', 'legacy_import');

create table trips.history_spans(
    vehicle_id uuid primary key references fleet.vehicles(id),
    imei text not null check (imei ~ '^[0-9]{15}$'),
    from_at timestamptz not null,
    until timestamptz not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (from_at < until)
);
