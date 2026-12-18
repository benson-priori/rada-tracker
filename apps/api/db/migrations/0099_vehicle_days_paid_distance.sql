-- The owner app's km per trip divides the paid runs' own distance by the paid runs (the user's yes, 2026-12-18):
-- km_m is every km a vehicle drove since the odometer (PR 56), so km_m over trips overstated a trip.
-- trips.vehicle_days gains paid_distance_m, the closed paid runs' distance (trips.is_paid_run, as paid_runs and
-- expected_cents count it), kept by the same trigger and backfilled from trips.trips. reports.fleet_day_t gains
-- trip_km_m, the sum of paid_distance_m; on a new database the type is created by types/reports.sql after this
-- migration, so it is altered only where it already exists.
alter table trips.vehicle_days
    add column paid_distance_m bigint not null default 0,
    add constraint vehicle_days_paid_distance_check check (paid_distance_m between 0 and distance_m);
alter table trips.vehicle_days
    alter column paid_distance_m drop default;

create or replace function trips.vehicle_days_apply() returns trigger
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
            paid_distance_m = d.paid_distance_m
                + case when v_new_paid then coalesce(new.distance_m, 0) else 0 end
                - case when v_old_paid then coalesce(old.distance_m, 0) else 0 end,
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
            paid_distance_m = d.paid_distance_m - case when v_old_paid then coalesce(old.distance_m, 0) else 0 end,
            taken_cents = d.taken_cents - coalesce(old.taken_cents, 0)
        where d.tenant_id = old.tenant_id and d.operating_day = old.operating_day and d.vehicle_id = old.vehicle_id;
    end if;
    if tg_op in ('UPDATE', 'INSERT') and new.status <> 'live' then
        insert into trips.vehicle_days as d(tenant_id, operating_day, vehicle_id, trips, paid_runs, expected_cents,
                                            distance_m, paid_distance_m, taken_cents)
        values (new.tenant_id, new.operating_day, new.vehicle_id, 1, v_new_paid::integer,
                case when v_new_paid then coalesce(new.expected_cents, 0) else 0 end,
                coalesce(new.distance_m, 0), case when v_new_paid then coalesce(new.distance_m, 0) else 0 end,
                coalesce(new.taken_cents, 0))
        on conflict (tenant_id, operating_day, vehicle_id) do update
        set trips = d.trips + 1,
            paid_runs = d.paid_runs + excluded.paid_runs,
            expected_cents = d.expected_cents + excluded.expected_cents,
            distance_m = d.distance_m + excluded.distance_m,
            paid_distance_m = d.paid_distance_m + excluded.paid_distance_m,
            taken_cents = d.taken_cents + excluded.taken_cents;
    end if;
    return null;
end $$;

do $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    if exists (select 1 from trips.trips t where t.status <> 'live') then
        update trips.vehicle_days d
        set paid_distance_m = s.m
        from (select t.tenant_id, t.operating_day, t.vehicle_id, sum(coalesce(t.distance_m, 0))::bigint as m
              from trips.trips t
              where t.status <> 'live' and trips.is_paid_run(t.close_reason)
              group by t.tenant_id, t.operating_day, t.vehicle_id) s
        where d.tenant_id = s.tenant_id and d.operating_day = s.operating_day and d.vehicle_id = s.vehicle_id;
    end if;
    perform set_config('app.bypass_rls', '', true);
    if to_regtype('reports.fleet_day_t') is not null then
        alter type reports.fleet_day_t add attribute trip_km_m bigint;
    end if;
end $$;
