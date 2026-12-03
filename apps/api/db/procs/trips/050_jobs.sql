-- trips.job_refresh_expected_takings: recompute what a route usually takes, per tenant, route and three-hour
-- band of the operating day.
-- Callers: rada_worker, nightly.
-- Parameters: p_days (1..365, how far back to look), p_min_n (a cell needs at least this many trips), p_limit
-- (1..100000 trips stamped per call).
-- Raises: RD400 window_invalid, limit_invalid.
-- Invariants: the window is replaced wholesale rather than accumulated, so a bad run is fixed by running it
-- again, and it is one statement with data-modifying CTEs rather than a temporary table, so it can also be run
-- twice inside one transaction. A cell below the minimum sample is deleted rather than published, because a median of two is a rumour
-- and the screen that quotes it would be lying with a number. Only paid runs with a matched amount count
-- (trips.is_paid_run: arrived or short_turn): a trip closed by a long stop, a gap in the data or the stale job is
-- not a route anyone rode, whatever its status. A history trip (trips.is_history) neither counts nor is stamped.
-- Returns the number of cells published, and how many trips of the window were stamped with their cell's median:
-- at most p_limit, so the stamping is a short write and the caller repeats while stamped equals p_limit. Each call
-- recomputes the cells (a read of the window, a write of at most one row per tenant, route and band), and a stamped
-- trip matches its cell, so the repeats converge. A stamped closed trip also moves its trips.vehicle_days row, held
-- until commit, so the call first waits for payments.job_process_inbox's placing lock and holds it to commit: the
-- stamp and the placing pass never take vehicle-day rows in crossed order. The worker passes a p_limit of at most
-- 1,000, so each hold is short.
drop function if exists trips.job_refresh_expected_takings(integer, integer);
create or replace function trips.job_refresh_expected_takings(p_days integer default 28, p_min_n integer default 5,
                                                              p_limit integer default 10000)
returns table(cells integer, stamped integer)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
begin
    if p_days is null or p_days not between 1 and 365 or p_min_n is null or p_min_n not between 2 and 1000 then
        raise exception 'days 1..365 and a minimum sample of 2..1000' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtextextended('payments.job_process_inbox', 0));
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    with fresh as (
        select t.tenant_id, t.route_key, trips.hour_band(t.started_at) as hour_band,
               percentile_cont(0.5) within group (order by t.taken_cents)::integer as median_cents,
               count(*)::integer as n
        from trips.trips t
        where trips.is_paid_run(t.close_reason) and t.route_key is not null and t.taken_cents is not null
          and t.started_at >= now() - make_interval(days => p_days)
          and not trips.is_history(t.vehicle_id, t.started_at)
        group by t.tenant_id, t.route_key, trips.hour_band(t.started_at)
        having count(*) >= p_min_n
    ), gone as (
        delete from trips.expected_takings e
        where not exists (select 1 from fresh f
                          where f.tenant_id = e.tenant_id and f.route_key = e.route_key
                            and f.hour_band = e.hour_band)
        returning 1
    ), written as (
        insert into trips.expected_takings(tenant_id, route_key, hour_band, median_cents, n)
        select f.tenant_id, f.route_key, f.hour_band, f.median_cents, f.n from fresh f
        on conflict (tenant_id, route_key, hour_band) do update
            set median_cents = excluded.median_cents, n = excluded.n, updated_at = now()
        returning 1
    )
    select count(*)::integer into cells from fresh;
    with stale as (
        select t.id, e.median_cents
        from trips.trips t
        join trips.expected_takings e
          on e.tenant_id = t.tenant_id and e.route_key = t.route_key and e.hour_band = trips.hour_band(t.started_at)
        where t.started_at >= now() - make_interval(days => p_days)
          and t.expected_cents is distinct from e.median_cents
          and not trips.is_history(t.vehicle_id, t.started_at)
        limit p_limit
    ), done as (
        update trips.trips t set expected_cents = s.median_cents from stale s where t.id = s.id
        returning 1
    )
    select count(*)::integer into stamped from done;
    return next;
end $$;

-- trips.job_close_stale_trips: close trips the engine left open because the tracker stopped reporting.
-- Callers: rada_worker, hourly.
-- Parameters: p_older_than (how much silence before a live trip is abandoned).
-- Raises: RD400 window_invalid.
-- Invariants: a tracker that loses power mid-trip would otherwise leave the vehicle permanently "on a trip".
-- Such a trip is closed by trips.close_stale (short, reason stale, stale_close set, one trips.trip_closed in the
-- engine's payload shape). The end time is the last thing actually known, the device's latest position, not now().
-- A trip the engine is writing at this moment is skipped, not waited for: the engine is about to say more about it.
-- If late records later reach the engine, the engine may resume and close the trip itself (see engine_apply).
-- A trip whose vehicle's engine state holds an arrival waiting on its stay entered a terminus and fell silent there,
-- which is how a tracker that sleeps on parking behaves, so it arrived: state -> 'pending' -> 'closed' is the engine's
-- own close of that arrival, at the entry with the trip's figures then, in engine_apply's trip and trip_closed shapes.
-- It is written by trips.engine_apply with the stored state and no cursor, so the trip, its details and its one
-- trips.trip_closed are exactly what the engine writes; when the tracker reports again the engine confirms the same
-- arrival, which rewrites the same trip and announces nothing twice. The engine state is taken with skip locked, as
-- the trip is: a vehicle the engine is writing is skipped. A pending close engine_apply refuses is logged as a warning
-- and the trip is closed stale instead.
-- A closed trip moves its trips.vehicle_days row, held until commit, so the call first waits for
-- payments.job_process_inbox's placing lock and holds it to commit, as job_refresh_expected_takings does: neither
-- takes vehicle-day rows in crossed order with the placing pass.
create or replace function trips.job_close_stale_trips(p_older_than interval default interval '6 hours')
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_n integer := 0;
    v_t record;
    v_state jsonb;
    v_version integer;
    v_closed jsonb;
begin
    if p_older_than is null or p_older_than < interval '1 hour' or p_older_than > interval '30 days' then
        raise exception 'the window is 1 hour to 30 days' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtextextended('payments.job_process_inbox', 0));
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    for v_t in
        select t.id, t.vehicle_id, t.started_at, greatest(t.started_at, coalesce(l.time, t.started_at)) as last_known,
               case when l.lat is null then null else jsonb_build_object('lat', l.lat, 'lon', l.lon) end as last_point
        from trips.trips t
        left join telemetry.latest l on l.imei = t.imei
        where t.status = 'live'
          and t.started_at < now() - p_older_than
          and coalesce(l.time, t.started_at) < now() - p_older_than
        for update of t skip locked
    loop
        select s.state, s.engine_version into v_state, v_version
        from trips.engine_states s where s.vehicle_id = v_t.vehicle_id for update skip locked;
        if not found and exists (select 1 from trips.engine_states s where s.vehicle_id = v_t.vehicle_id) then
            continue;
        end if;
        v_closed := v_state -> 'pending' -> 'closed';
        if jsonb_typeof(v_closed) = 'object' then
            begin
                if (v_closed -> 'trip' ->> 'started_at')::timestamptz = v_t.started_at then
                    perform trips.engine_apply(v_t.vehicle_id, v_state, null, null, v_version,
                                               jsonb_build_array(v_closed -> 'trip'),
                                               jsonb_build_array(v_closed -> 'event'));
                    v_n := v_n + 1;
                    continue;
                end if;
            exception when sqlstate 'RD400' or sqlstate 'RD404' or sqlstate 'RD409' or invalid_datetime_format
                           or datetime_field_overflow then
                raise warning 'the pending arrival of vehicle % was refused (%); its trip is closed stale',
                              v_t.vehicle_id, sqlerrm;
            end;
        end if;
        if trips.close_stale(v_t.id, v_t.last_known, v_t.last_point) then
            v_n := v_n + 1;
        end if;
    end loop;
    return v_n;
end $$;
