-- The back-fill: the last days of every vehicle the trip engine runs, queued for the re-run (070_rerun.sql) one
-- operating day at a time, so the worker rebuilds them under the engine and thresholds now in force.

-- trips.rerun_enqueue_days: queue the last p_days operating days, today included, each bounded to its day.
-- Callers: trips.rerun_back_fill, trips.rules_adopt_back, trips.thresholds_set and fleet.zone_routes_auto_publish;
-- no role.
-- Parameters: p_days, checked by the callers; p_tenant, one tenant's vehicles only (null for every tenant).
-- Returns: the rows inserted or updated.
-- Invariants: active vehicles of active tenants with an engine state, the ones trips.rerun_work_list serves; a day is
-- queued only where a device link overlaps it, from the later of the day's start and the link's start. A row already
-- queued keeps its queued_at and the earlier late_from, and its revision grows, so an apply built from an older read
-- is refused and the day is served again; a row a late record queued stays unbounded, so it still runs to now.
drop function if exists trips.rerun_enqueue_days(integer);
create or replace function trips.rerun_enqueue_days(p_days integer, p_tenant uuid default null)
returns integer
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_today date := core.operating_day(now());
    v_n integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    insert into trips.rerun_queue as q (vehicle_id, day, late_from, day_bounded)
    select s.vehicle_id, d.day, greatest(b.start_at, min(l.effective_from)), true
    from trips.engine_states s
    join fleet.vehicles v on v.id = s.vehicle_id and v.status = 'active'
    join tenancy.tenants t on t.id = v.tenant_id and t.status = 'active'
                           and (p_tenant is null or t.id = p_tenant)
    cross join lateral (select v_today - k as day from generate_series(0, p_days - 1) k) d
    cross join lateral core.operating_day_bounds(d.day) b
    join fleet.vehicle_devices l on l.vehicle_id = s.vehicle_id and l.effective_from < b.end_at
                                and (l.effective_to is null or l.effective_to > b.start_at)
    group by s.vehicle_id, d.day, b.start_at
    on conflict (vehicle_id, day) do update
        set late_from = least(q.late_from, excluded.late_from), revision = q.revision + 1, touched_at = now(),
            day_bounded = q.day_bounded and excluded.day_bounded;
    get diagnostics v_n = row_count;
    return v_n;
end $$;

-- trips.rerun_back_fill: a staff super queues the last p_days operating days of every fitted vehicle for the re-run,
-- after a change to the trip engine.
-- Callers: rada_api (radactl, staff with engine_thresholds).
-- Parameters: p_actor, p_days (1..60).
-- Returns: the rows queued or bumped.
-- Raises: RD403 from identity.assert_staff; RD400 days_invalid.
-- Invariants: as trips.rerun_enqueue_days; audited with the days and the rows.
create or replace function trips.rerun_back_fill(p_actor uuid, p_days integer default 28)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog
as $$
declare
    v_n integer;
begin
    perform identity.assert_staff(p_actor, 'engine_thresholds');
    if p_days is null or p_days not between 1 and 60 then
        raise exception 'days is 1 to 60' using errcode = 'RD400', hint = 'days_invalid';
    end if;
    v_n := trips.rerun_enqueue_days(p_days);
    perform audit.record(p_actor, null, 'trips.rerun_back_fill', jsonb_build_object('days', p_days, 'rows', v_n));
    return v_n;
end $$;
