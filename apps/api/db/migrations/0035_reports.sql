-- Reports (docs/handoffs/specs/reports.md): km from the odometer (IO 16), the trips index the export pages on, and
-- the indexes that keep the takings' pending and unmatched money off the day's whole payment list and the cash
-- hand-ins off every tenant's history, and trips.vehicle_days: each vehicle-day's closed trips summed, kept by a
-- trigger on every write to trips.trips so the reports read one row per vehicle-day (PLANS.md).
-- The running reading is kept per vehicle beside the engine's cursor, outside the engine's own state, so a state
-- reset never loses it; it names the device link it was read under, so another link restarts the chain.
alter table trips.engine_states
    add column odo_link uuid references fleet.vehicle_devices(id),
    add column odo_at timestamptz,
    add column odo_m bigint check (odo_m >= 0),
    add constraint engine_states_odo_whole check (num_nulls(odo_link, odo_at, odo_m) in (0, 3));

-- The tenant is in the key, as in trips.vehicle_days, so a vehicle that changed tenant mid-day starts a row under
-- the new tenant and never adds its km to the old tenant's row.
create table trips.odometer_days(
    tenant_id uuid not null references tenancy.tenants(id),
    operating_day date not null,
    vehicle_id uuid not null references fleet.vehicles(id),
    km_m bigint not null check (km_m >= 0),
    anomalies integer not null check (anomalies >= 0),
    decreases integer not null check (decreases >= 0),
    first_at timestamptz not null,
    last_at timestamptz not null,
    updated_at timestamptz not null default now(),
    constraint odometer_days_pkey primary key (tenant_id, operating_day, vehicle_id),
    constraint odometer_days_span check (last_at >= first_at)
);
alter table trips.odometer_days enable row level security;
alter table trips.odometer_days force row level security;

create index trips_by_tenant_start on trips.trips(tenant_id, started_at, id);
create index payments_loose_by_day on payments.payments(tenant_id, operating_day) include (vehicle_id, amount_cents)
    where state in ('pending', 'unmatched') and vehicle_id is not null;
create index cash_handins_by_tenant_day on payments.cash_handins(tenant_id, operating_day)
    include (vehicle_id, amount_cents);

-- The tenant is in the key, so a vehicle that changed tenant mid-day would never sum two tenants' trips into one
-- row. paid_runs and expected_cents are counted through trips.is_paid_run as it is now: a change to that rule needs
-- a migration that rebuilds this table.
create table trips.vehicle_days(
    tenant_id uuid not null references tenancy.tenants(id),
    operating_day date not null,
    vehicle_id uuid not null references fleet.vehicles(id),
    trips integer not null check (trips >= 0),
    paid_runs integer not null check (paid_runs between 0 and trips),
    expected_cents bigint not null check (expected_cents >= 0),
    distance_m bigint not null check (distance_m >= 0),
    taken_cents bigint not null check (taken_cents >= 0),
    constraint vehicle_days_pkey primary key (tenant_id, operating_day, vehicle_id)
);

create function trips.vehicle_days_apply() returns trigger
language plpgsql
set search_path = pg_catalog
as $$
declare
    v_old_paid boolean := tg_op <> 'INSERT' and trips.is_paid_run(old.close_reason);
    v_new_paid boolean := tg_op <> 'DELETE' and trips.is_paid_run(new.close_reason);
begin
    if tg_op = 'UPDATE' and old.status <> 'live' and new.status <> 'live' and old.tenant_id = new.tenant_id
       and old.vehicle_id = new.vehicle_id and old.operating_day = new.operating_day then
        update trips.vehicle_days d
        set paid_runs = d.paid_runs + v_new_paid::integer - v_old_paid::integer,
            expected_cents = d.expected_cents
                + case when v_new_paid then coalesce(new.expected_cents, 0) else 0 end
                - case when v_old_paid then coalesce(old.expected_cents, 0) else 0 end,
            distance_m = d.distance_m + coalesce(new.distance_m, 0) - coalesce(old.distance_m, 0),
            taken_cents = d.taken_cents + coalesce(new.taken_cents, 0) - coalesce(old.taken_cents, 0)
        where d.tenant_id = new.tenant_id and d.operating_day = new.operating_day and d.vehicle_id = new.vehicle_id;
        return null;
    end if;
    if tg_op in ('UPDATE', 'DELETE') and old.status <> 'live' then
        update trips.vehicle_days d
        set trips = d.trips - 1,
            paid_runs = d.paid_runs - v_old_paid::integer,
            expected_cents = d.expected_cents - case when v_old_paid then coalesce(old.expected_cents, 0) else 0 end,
            distance_m = d.distance_m - coalesce(old.distance_m, 0),
            taken_cents = d.taken_cents - coalesce(old.taken_cents, 0)
        where d.tenant_id = old.tenant_id and d.operating_day = old.operating_day and d.vehicle_id = old.vehicle_id;
    end if;
    if tg_op in ('UPDATE', 'INSERT') and new.status <> 'live' then
        insert into trips.vehicle_days as d(tenant_id, operating_day, vehicle_id, trips, paid_runs, expected_cents,
                                            distance_m, taken_cents)
        values (new.tenant_id, new.operating_day, new.vehicle_id, 1, v_new_paid::integer,
                case when v_new_paid then coalesce(new.expected_cents, 0) else 0 end,
                coalesce(new.distance_m, 0), coalesce(new.taken_cents, 0))
        on conflict (tenant_id, operating_day, vehicle_id) do update
        set trips = d.trips + 1,
            paid_runs = d.paid_runs + excluded.paid_runs,
            expected_cents = d.expected_cents + excluded.expected_cents,
            distance_m = d.distance_m + excluded.distance_m,
            taken_cents = d.taken_cents + excluded.taken_cents;
    end if;
    return null;
end $$;
create trigger vehicle_days_on_insert after insert on trips.trips
    for each row when (new.status <> 'live') execute function trips.vehicle_days_apply();
create trigger vehicle_days_on_update
    after update of status, close_reason, expected_cents, taken_cents, distance_m, operating_day, vehicle_id,
                    tenant_id
    on trips.trips
    for each row when (old.status <> 'live' or new.status <> 'live') execute function trips.vehicle_days_apply();
create trigger vehicle_days_on_delete after delete on trips.trips
    for each row when (old.status <> 'live') execute function trips.vehicle_days_apply();

do $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    if exists (select 1 from trips.trips t where t.status <> 'live') then
        insert into trips.vehicle_days(tenant_id, operating_day, vehicle_id, trips, paid_runs, expected_cents,
                                       distance_m, taken_cents)
        select t.tenant_id, t.operating_day, t.vehicle_id, count(*),
               count(*) filter (where trips.is_paid_run(t.close_reason)),
               coalesce(sum(t.expected_cents) filter (where trips.is_paid_run(t.close_reason)), 0),
               coalesce(sum(t.distance_m), 0), coalesce(sum(t.taken_cents), 0)
        from trips.trips t
        where t.status <> 'live'
        group by t.tenant_id, t.operating_day, t.vehicle_id;
    end if;
    perform set_config('app.bypass_rls', '', true);
end $$;
alter table trips.vehicle_days enable row level security;
alter table trips.vehicle_days force row level security;
