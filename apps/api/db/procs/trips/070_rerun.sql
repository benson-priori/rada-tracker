-- The late-records re-run (rada/trips/rerun.py): a vehicle's window rebuilt after telemetry.ingest_batch stored
-- positions at or before its engine cursor, which the live engine never reads. The window runs from a quiet point
-- before the late record (the end of the trip before it, or the start of its operating day) to the next quiet point
-- the live engine has passed (the start of its open trip, or just past its cursor), so the replay never crosses a
-- trip the live engine holds, and the engine's state, cursor, events and odometer stay as they are.
-- Callers: rada_worker, for all four. Each lifts RLS, because the worker serves vehicles across tenants.

-- trips.rerun_work_list: the queued vehicle-days whose late record the live engine has passed at a quiet point.
-- Parameters: p_limit (1..1000), p_settle (0 to 1 hour: how long a row rests after its last late batch, so a tracker
-- flushing its buffer finishes before the rebuild).
-- Raises: RD400 limit_invalid, settle_invalid.
-- Invariants: a row is listed when the vehicle's open trip started after late_from, or it has no open trip and its
-- cursor is at or past late_from; a late record inside the open trip waits for that trip to close. Active vehicles of
-- active tenants only, as trips.engine_work_list, and the oldest queued first. Read only and unlocked: two workers
-- may list the same row, and rerun_apply's locks and revision check keep that correct. tenant_id is the vehicle's
-- tenant, so the worker re-runs each day under that tenant's engine (trips.engine_version_for).
do $$ begin
    if pg_get_function_result(to_regprocedure('trips.rerun_work_list(integer, interval)')) not like '%tenant_id%' then
        drop function trips.rerun_work_list(integer, interval);
    end if;
end $$;
create or replace function trips.rerun_work_list(p_limit integer default 100,
                                                 p_settle interval default interval '2 minutes')
returns table(vehicle_id uuid, day date, late_from timestamptz, tenant_id uuid)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'limit out of range' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    if p_settle is null or p_settle < interval '0' or p_settle > interval '1 hour' then
        raise exception 'the settle time is 0 to 1 hour' using errcode = 'RD400', hint = 'settle_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select q.vehicle_id, q.day, q.late_from, v.tenant_id
        from trips.rerun_queue q
        join fleet.vehicles v on v.id = q.vehicle_id and v.status = 'active'
        join tenancy.tenants t on t.id = v.tenant_id and t.status = 'active'
        join trips.engine_states s on s.vehicle_id = q.vehicle_id
        left join trips.trips l on l.vehicle_id = q.vehicle_id and l.status = 'live'
        where q.touched_at <= now() - p_settle
          and (l.started_at > q.late_from or (l.id is null and s.cursor_time >= q.late_from))
        order by q.queued_at, q.vehicle_id, q.day
        limit p_limit;
end $$;

-- trips.rerun_window: what the re-run of one queued vehicle-day needs.
-- Parameters: p_vehicle, p_day.
-- Raises: RD404 vehicle_not_found, rerun_none; RD409 rerun_not_ready, zones_unpublished.
-- Invariants: from_at is a quiet point before late_from: the latest end of a closed trip the late record cannot
-- continue (any close but gap or stale) from the operating day before late_from's onwards, or the start of
-- late_from's operating day when that is later and no stored trip spans it. A gap or stale close is stepped past, so
-- the trip a tracker going dark cut short is rebuilt with its late tail. When a trip spans the day's start and no
-- quiet end is in reach, from_at is the latest end of a closed trip before late_from, else the day's start. until
-- is the start of the open trip, else 1 microsecond past the cursor; a day-bounded row (trips.rerun_enqueue_days)
-- stops sooner, at the end of the stored closed trip running over the end of its operating day, else that day's
-- end. until lies after late_from (rerun_not_ready otherwise, which rerun_work_list never lists). trips is every
-- stored closed trip starting inside
-- (from_at, until), as [{id, started_at, ended_at}] in start order, times in trips.iso_utc's form; rerun_apply must
-- account for each one. imei is the device linked at late_from. The zones and routes are the tenant's newest
-- published set, as trips.history_plan. revision goes back to rerun_apply unchanged.
do $$ begin
    if pg_get_function_result(to_regprocedure('trips.rerun_window(uuid, date)')) not like '%routes%' then
        drop function trips.rerun_window(uuid, date);
    end if;
end $$;
create or replace function trips.rerun_window(p_vehicle uuid, p_day date)
returns table(imei text, from_at timestamptz, until timestamptz, late_from timestamptz, revision integer,
              zone_set_version integer, zones jsonb, trips jsonb, routes jsonb)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
declare
    v_tenant uuid;
    v_q trips.rerun_queue;
    v_from timestamptz;
    v_until timestamptz;
    v_imei text;
    v_version integer;
    v_zones jsonb;
    v_routes jsonb;
    v_day timestamptz;
    v_spanned boolean;
    v_end timestamptz;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = p_vehicle;
    if v_tenant is null then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    select * into v_q from trips.rerun_queue q where q.vehicle_id = p_vehicle and q.day = p_day;
    if v_q.vehicle_id is null then
        raise exception 'nothing is queued for that vehicle and day' using errcode = 'RD404', hint = 'rerun_none';
    end if;
    select coalesce((select t.started_at from trips.trips t where t.vehicle_id = p_vehicle and t.status = 'live'),
                    (select s.cursor_time + interval '1 microsecond' from trips.engine_states s
                     where s.vehicle_id = p_vehicle))
      into v_until;
    if v_q.day_bounded and v_until is not null then
        v_end := (core.operating_day_bounds(p_day)).end_at;
        select least(v_until, coalesce(max(t.ended_at), v_end)) into v_until
        from trips.trips t
        where t.vehicle_id = p_vehicle and t.status <> 'live' and t.started_at < v_end and t.ended_at > v_end;
    end if;
    if v_until is null or v_until <= v_q.late_from then
        raise exception 'the live engine has not passed a quiet point after the late record'
            using errcode = 'RD409', hint = 'rerun_not_ready';
    end if;
    v_day := (core.operating_day_bounds(core.operating_day(v_q.late_from))).start_at;
    select max(t.ended_at) into v_from
    from trips.trips t
    where t.vehicle_id = p_vehicle and t.status <> 'live'
      and t.started_at >= v_day - interval '1 day' and t.started_at < v_q.late_from and t.ended_at < v_q.late_from
      and t.close_reason is distinct from 'gap' and t.close_reason is distinct from 'stale' and not t.stale_close;
    select t.ended_at > v_day into v_spanned
    from trips.trips t
    where t.vehicle_id = p_vehicle and t.started_at < v_day
    order by t.started_at desc
    limit 1;
    if not coalesce(v_spanned, false) then
        v_from := greatest(v_from, v_day);
    end if;
    if v_from is null then
        select max(t.ended_at) into v_from
        from (select t.ended_at from trips.trips t
              where t.vehicle_id = p_vehicle and t.status <> 'live' and t.started_at < v_q.late_from
              order by t.started_at desc
              limit 2) t
        where t.ended_at < v_q.late_from;
    end if;
    v_from := coalesce(v_from, v_day);
    select d.imei into v_imei from fleet.vehicle_devices d
    where d.vehicle_id = p_vehicle and d.effective_from <= v_q.late_from
      and (d.effective_to is null or d.effective_to > v_q.late_from);
    select z.version, z.zones, z.routes into v_version, v_zones, v_routes
    from fleet.zone_set_for_engine(v_tenant) z;
    if v_version is null then
        raise exception 'the owner has no published zones' using errcode = 'RD409', hint = 'zones_unpublished';
    end if;
    return query
        select v_imei, v_from, v_until, v_q.late_from, v_q.revision, v_version, v_zones,
               coalesce((select jsonb_agg(jsonb_build_object('id', t.id, 'started_at', trips.iso_utc(t.started_at),
                                                            'ended_at', trips.iso_utc(t.ended_at))
                                          order by t.started_at)
                         from trips.trips t
                         where t.vehicle_id = p_vehicle and t.status <> 'live'
                           and t.started_at > v_from and t.started_at < v_until), '[]'::jsonb),
               v_routes;
end $$;

-- trips.rerun_positions: a re-run window's positions after a time cursor.
-- Parameters: p_vehicle, p_after (exclusive; null = from the beginning), p_until (exclusive; null = no end), p_limit
-- (clamped to 1..5000).
-- Raises: nothing.
-- Invariants: as telemetry.positions_since, across the vehicle's device links: a position is read under the link in
-- force at its time (from inclusive, to exclusive), so a swapped device feeds the right vehicle; never a quarantined
-- row; ordered by (time, seq); a time group is never split by the limit.
create or replace function trips.rerun_positions(p_vehicle uuid, p_after timestamptz, p_until timestamptz,
                                                 p_limit integer default 5000)
returns setof telemetry.position_t
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
declare
    v_after timestamptz := coalesce(p_after, '-infinity'::timestamptz);
    v_until timestamptz := coalesce(p_until, 'infinity'::timestamptz);
    v_limit integer := greatest(1, least(coalesce(p_limit, 5000), 5000));
    v_cut timestamptz;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select p.time into v_cut
    from fleet.vehicle_devices d
    join telemetry.positions p on p.imei = d.imei and p.time >= d.effective_from
                              and p.time < coalesce(d.effective_to, 'infinity'::timestamptz)
    where d.vehicle_id = p_vehicle and p.time > v_after and p.time < v_until and not p.quarantined
    order by p.time
    limit 1 offset v_limit - 1;
    if not found then
        v_cut := 'infinity'::timestamptz;
    end if;
    return query
        select p.seq, p.imei, p.time, p.received_at, p.lat, p.lon, p.alt, p.angle, p.sats, p.speed, p.priority,
               p.event_io, p.io, p.quarantined
        from fleet.vehicle_devices d
        join telemetry.positions p on p.imei = d.imei and p.time >= d.effective_from
                                  and p.time < coalesce(d.effective_to, 'infinity'::timestamptz)
        where d.vehicle_id = p_vehicle and p.time > v_after and p.time < v_until and p.time <= v_cut
          and not p.quarantined
        order by p.time, p.seq;
end $$;

-- trips.rerun_apply: replace a re-run window's closed trips with the rebuilt ones. All of it or none of it.
-- Parameters: p_vehicle, p_day, p_revision (from rerun_window), p_from_at and p_until (the window), p_engine_version,
-- p_trips (at most 500, the trip shape of trips.engine_apply, each closed, each with "id": the stored trip it
-- replaces, or null for a new one), p_gone (the stored trips no rebuilt trip replaces), p_stage (as
-- payments.job_process_inbox's: how long before a departure a fare paid at the stage still belongs to it),
-- p_excursions (at most 500, the window's rebuilt excursions, as trips.excursions_apply takes them).
-- Raises: RD404 vehicle_not_found; RD400 window_invalid, trips_invalid, trip_times_invalid, stage_invalid,
-- excursions_invalid; RD409 rerun_stale, engine_moved, outside_window.
-- Invariants:
--  - Locks in the payment jobs' order: the inbox placing lock first, waited on as the stale and expected-takings jobs
--    do, so vehicle-day rows are never taken in crossed order; then the vehicle's engine state, which engine_apply
--    locks too, so the live engine writes nothing for this vehicle meanwhile; then the queue row; then the payments
--    on the window's stored trips and the vehicle's unmatched ones the window may cover, before those trips, the
--    order the inbox, hand assignment and reversal take them.
--  - Refused with nothing written unless the queue row still has p_revision (rerun_stale: a later late batch or
--    another worker's apply came first, and the row is served again), the live engine's open trip starts at or after
--    p_until and its cursor is no earlier than 1 microsecond before it (engine_moved), and the kept ids and p_gone
--    are exactly the stored closed trips starting inside (p_from_at, p_until) (rerun_stale). Every rebuilt trip starts
--    inside the window and ends by p_until (outside_window), so no trip the live engine holds is touched.
--  - The stored excursions leaving inside (p_from_at, p_until) are replaced by p_excursions, each of which leaves
--    inside the window and ends by p_until (outside_window).
--  - A kept trip is updated in place by id, its start, end and operating day moved to the rebuilt trip's, so its
--    payments, assignments, alerts and learned visit stay joined; its expected_cents stamp waits for the nightly
--    refresh. Its matched payments a move leaves outside it (after its end, or before its start by more than p_stage
--    when it leaves a known zone, else before its start) are placed again as a gone trip's are. A new trip is
--    inserted. A trip, kept or new, whose start another trip already holds, a gone one included, refuses the call
--    (rerun_stale).
--  - A gone trip's matched payments are placed again by the inbox rule (030_job_process_inbox: the trip in progress at
--    trans_time, else the first departure from a known zone within p_stage after it), else unmatched with the inbox's
--    reason. The vehicle's unmatched payments with no trip and a trans_time in (p_from_at - p_stage, p_until], left
--    so because their trip came late, are placed by the same rule and matched, else left as they are; the audit row
--    counts them as from_unmatched. A gone trip's other payments, its payments.assignments trail rows and its alerts
--    move to the rebuilt trip in progress at its start, if there is one. Then it is deleted if nothing points at it
--    (its learned visit cascades), else kept and counted in kept_referenced.
--  - taken_cents is recomputed as payments.job_invariants' trip_totals rule (matched and assigned payments) for every
--    rebuilt trip and every trip a payment left or joined. No event, SMS, engine state, cursor or odometer change. One
--    audit row on the machine path names the window and the counts, because money moved. The queue row is deleted.
--  - A day-bounded row (trips.rerun_enqueue_days) whose last rebuilt trip closes as gap, which is how the replay cuts
--    a trip still open where the window ends, queues the next operating day again from that trip's start, bounded,
--    unless that day is after today. A row already queued keeps its queued_at and the earlier late_from, and its
--    revision grows, as rerun_enqueue_days', so the cut trip is rebuilt whole with the next day.
-- Returns the trips written, the gone trips deleted and kept, and the payments placed by the rule (both kinds), left
-- unmatched and moved.
drop function if exists trips.rerun_apply(uuid, date, integer, timestamptz, timestamptz, integer, jsonb, uuid[],
                                          interval);
create or replace function trips.rerun_apply(p_vehicle uuid, p_day date, p_revision integer, p_from_at timestamptz,
                                             p_until timestamptz, p_engine_version integer, p_trips jsonb,
                                             p_gone uuid[], p_stage interval default interval '30 minutes',
                                             p_excursions jsonb default '[]'::jsonb)
returns table(written integer, deleted integer, kept_referenced integer, rematched integer, unmatched integer,
              moved integer)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_tenant uuid;
    v_revision integer;
    v_cursor timestamptz;
    v_kept uuid[];
    v_gone uuid[] := coalesce(p_gone, '{}'::uuid[]);
    v_touched uuid[] := '{}'::uuid[];
    v_t jsonb;
    v_id uuid;
    v_started timestamptz;
    v_ended timestamptz;
    v_imei text;
    v_g trips.trips;
    v_cover uuid;
    v_p record;
    v_trip uuid;
    v_n integer;
    v_written integer := 0;
    v_deleted integer := 0;
    v_kept_ref integer := 0;
    v_rematched integer := 0;
    v_unmatched integer := 0;
    v_from_unmatched integer := 0;
    v_moved integer := 0;
    v_reasons text[];
    v_x record;
    v_bounded boolean;
    v_last jsonb;
    v_shifted boolean;
    v_replace uuid[] := '{}'::uuid[];
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = p_vehicle;
    if v_tenant is null then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    if p_from_at is null or p_until is null or p_from_at >= p_until then
        raise exception 'the window needs from_at before until' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_stage is null or p_stage < interval '1 minute' or p_stage > payments.stage_window_max() then
        raise exception 'the stage window is 1 minute..%', payments.stage_window_max()
            using errcode = 'RD400', hint = 'stage_invalid';
    end if;
    if p_trips is null or jsonb_typeof(p_trips) <> 'array' or jsonb_array_length(p_trips) > 500 then
        raise exception 'trips must be an array of at most 500' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    begin
        v_kept := array(select (e ->> 'id')::uuid from jsonb_array_elements(p_trips) e
                        where jsonb_typeof(e) = 'object' and e ->> 'id' is not null);
    exception when others then
        raise exception 'a trip id is a uuid or null' using errcode = 'RD400', hint = 'trips_invalid';
    end;

    perform pg_advisory_xact_lock(hashtextextended('payments.job_process_inbox', 0));
    select s.cursor_time into v_cursor from trips.engine_states s where s.vehicle_id = p_vehicle for update;
    select q.revision, q.day_bounded into v_revision, v_bounded from trips.rerun_queue q
    where q.vehicle_id = p_vehicle and q.day = p_day for update;
    if v_revision is distinct from p_revision then
        raise exception 'the window is out of date' using errcode = 'RD409', hint = 'rerun_stale';
    end if;
    if v_cursor is null or v_cursor + interval '1 microsecond' < p_until
       or exists (select 1 from trips.trips t
                  where t.vehicle_id = p_vehicle and t.status = 'live' and t.started_at < p_until) then
        raise exception 'the live engine holds that window' using errcode = 'RD409', hint = 'engine_moved';
    end if;
    perform 1 from payments.payments p
    where p.id in (select p2.id from payments.payments p2
                   join trips.trips t on t.id = p2.trip_id
                   where t.vehicle_id = p_vehicle and t.status <> 'live' and t.started_at > p_from_at
                     and t.started_at < p_until
                   union all
                   select p2.id from payments.payments p2
                   where p2.vehicle_id = p_vehicle and p2.state = 'unmatched' and p2.trip_id is null
                     and p2.trans_time > p_from_at - p_stage and p2.trans_time <= p_until)
    order by p.id
    for update;
    perform 1 from trips.trips t
    where t.vehicle_id = p_vehicle and t.status <> 'live' and t.started_at > p_from_at and t.started_at < p_until
    for update;
    if (select array_agg(x order by x) from unnest(v_kept || v_gone) x)
       is distinct from (select array_agg(t.id order by t.id) from trips.trips t
                         where t.vehicle_id = p_vehicle and t.status <> 'live'
                           and t.started_at > p_from_at and t.started_at < p_until) then
        raise exception 'the kept and gone trips are not the window''s stored trips'
            using errcode = 'RD409', hint = 'rerun_stale';
    end if;

    for v_t in select e from jsonb_array_elements(p_trips) e order by (e ->> 'started_at') loop
        if jsonb_typeof(v_t) <> 'object' or (v_t ->> 'status') is null or (v_t ->> 'status') not in ('done', 'short')
           or (v_t ? 'route_key' and (v_t ->> 'route_key') !~ '^[a-z0-9-]{1,60}$') then
            raise exception 'each trip is closed, with a route key of [a-z0-9-]'
                using errcode = 'RD400', hint = 'trips_invalid';
        end if;
        v_reasons := trips.trip_reasons(coalesce(p_engine_version, 1), v_t);
        begin
            v_started := (v_t ->> 'started_at')::timestamptz;
            v_ended := (v_t ->> 'ended_at')::timestamptz;
        exception when others then
            raise exception 'trip times must be timestamps' using errcode = 'RD400', hint = 'trip_times_invalid';
        end;
        if v_started is null or v_ended is null or v_ended <= v_started then
            raise exception 'a finished trip needs ended_at after started_at'
                using errcode = 'RD400', hint = 'trip_times_invalid';
        end if;
        if v_started <= p_from_at or v_started >= p_until or v_ended > p_until then
            raise exception 'the trip lies outside the window' using errcode = 'RD409', hint = 'outside_window';
        end if;
        select d.imei into v_imei from fleet.vehicle_devices d
        where d.vehicle_id = p_vehicle and d.effective_from <= v_started
          and (d.effective_to is null or d.effective_to > v_started);
        v_id := (v_t ->> 'id')::uuid;
        if v_id is not null then
            if exists (select 1 from trips.trips t
                       where t.vehicle_id = p_vehicle and t.started_at = v_started and t.id <> v_id) then
                raise exception 'another trip already starts at %', v_started
                    using errcode = 'RD409', hint = 'rerun_stale';
            end if;
            select t.started_at <> v_started or t.ended_at is distinct from v_ended into v_shifted
            from trips.trips t where t.id = v_id;
            update trips.trips t
            set imei = v_imei, status = v_t ->> 'status', started_at = v_started, ended_at = v_ended,
                operating_day = core.operating_day(v_started),
                start_zone = left(v_t ->> 'start_zone', 60), end_zone = left(v_t ->> 'end_zone', 60),
                via = coalesce(v_t -> 'via', '[]'::jsonb), far_point = v_t -> 'far_point',
                distance_m = (v_t ->> 'distance_m')::integer, duration_s = (v_t ->> 'duration_s')::integer,
                max_speed = (v_t ->> 'max_speed')::integer, stops = (v_t ->> 'stops')::integer,
                route_key = v_t ->> 'route_key', zone_set_version = (v_t ->> 'zone_set_version')::integer,
                engine_version = coalesce(p_engine_version, 1), close_reason = v_t ->> 'reason',
                reasons = v_reasons, stale_close = false, updated_at = now()
            where t.id = v_id;
            if v_shifted then
                v_replace := v_replace || array(
                    select p.id from payments.payments p
                    where p.trip_id = v_id and p.state = 'matched'
                      and (p.trans_time > v_ended
                           or p.trans_time < v_started - case when v_t ->> 'start_zone' is null then interval '0'
                                                              else p_stage end));
            end if;
        else
            insert into trips.trips(tenant_id, vehicle_id, imei, status, started_at, ended_at, start_zone, end_zone,
                                    via, far_point, distance_m, duration_s, max_speed, stops, route_key,
                                    zone_set_version, engine_version, operating_day, close_reason, reasons)
            values (v_tenant, p_vehicle, v_imei, v_t ->> 'status', v_started, v_ended,
                    left(v_t ->> 'start_zone', 60), left(v_t ->> 'end_zone', 60),
                    coalesce(v_t -> 'via', '[]'::jsonb), v_t -> 'far_point',
                    (v_t ->> 'distance_m')::integer, (v_t ->> 'duration_s')::integer,
                    (v_t ->> 'max_speed')::integer, (v_t ->> 'stops')::integer, v_t ->> 'route_key',
                    (v_t ->> 'zone_set_version')::integer, coalesce(p_engine_version, 1),
                    core.operating_day(v_started), v_t ->> 'reason', v_reasons)
            on conflict (vehicle_id, started_at) do nothing
            returning id into v_id;
            if v_id is null then
                raise exception 'another trip already starts at %', v_started
                    using errcode = 'RD409', hint = 'rerun_stale';
            end if;
        end if;
        perform trips.trip_details_apply(v_id, v_t);
        v_touched := v_touched || v_id;
        v_written := v_written + 1;
    end loop;
    delete from trips.excursions e
    where e.vehicle_id = p_vehicle and e.exited_at > p_from_at and e.exited_at < p_until;
    select * into v_x from trips.excursions_apply(p_vehicle, v_tenant, p_engine_version, p_excursions, 500);
    if v_x.first_exit <= p_from_at or v_x.last_end > p_until then
        raise exception 'an excursion lies outside the window' using errcode = 'RD409', hint = 'outside_window';
    end if;

    for v_p in
        select p.id, p.trans_time, p.state from payments.payments p
        where (p.trip_id = any (v_gone) and p.state = 'matched') or p.id = any (v_replace)
           or (p.vehicle_id = p_vehicle and p.state = 'unmatched' and p.trip_id is null
               and p.trans_time > p_from_at - p_stage and p.trans_time <= p_until)
        order by p.trans_time
        for update
    loop
        select t.id into v_trip from trips.trips t
        where t.vehicle_id = p_vehicle and t.id <> all (v_gone) and t.started_at <= v_p.trans_time
          and (t.ended_at is null or t.ended_at >= v_p.trans_time)
        order by t.started_at desc limit 1;
        if v_trip is null then
            select t.id into v_trip from trips.trips t
            where t.vehicle_id = p_vehicle and t.id <> all (v_gone) and t.started_at > v_p.trans_time
              and t.started_at <= v_p.trans_time + p_stage and t.start_zone is not null
            order by t.started_at limit 1;
        end if;
        if v_trip is not null then
            update payments.payments p set state = 'matched', trip_id = v_trip, reason = null, updated_at = now()
            where p.id = v_p.id;
            v_touched := v_touched || v_trip;
            v_rematched := v_rematched + 1;
            if v_p.state = 'unmatched' then
                v_from_unmatched := v_from_unmatched + 1;
            end if;
        elsif v_p.state = 'matched' then
            update payments.payments p
            set state = 'unmatched', trip_id = null, reason = 'no trip around that time', updated_at = now()
            where p.id = v_p.id;
            v_unmatched := v_unmatched + 1;
        end if;
    end loop;

    for v_g in select t.* from trips.trips t where t.id = any (v_gone) order by t.started_at loop
        select t.id into v_cover from trips.trips t
        where t.id = any (v_touched) and t.vehicle_id = p_vehicle and t.status <> 'live'
          and t.started_at <= v_g.started_at and t.ended_at >= v_g.started_at
        order by t.started_at desc limit 1;
        if v_cover is not null then
            update payments.payments p set trip_id = v_cover, updated_at = now() where p.trip_id = v_g.id;
            get diagnostics v_n = row_count;
            v_moved := v_moved + v_n;
            update payments.assignments a set trip_id = v_cover where a.trip_id = v_g.id;
            update alerts.alerts a set trip_id = v_cover where a.trip_id = v_g.id;
            v_touched := v_touched || v_cover;
        end if;
        if exists (select 1 from payments.payments p where p.trip_id = v_g.id)
           or exists (select 1 from payments.assignments a where a.trip_id = v_g.id)
           or exists (select 1 from alerts.alerts a where a.trip_id = v_g.id) then
            v_kept_ref := v_kept_ref + 1;
        else
            delete from trips.trips t where t.id = v_g.id;
            v_deleted := v_deleted + 1;
        end if;
    end loop;

    update trips.trips t set taken_cents = s.cents, updated_at = now()
    from (select x.id, coalesce((select sum(p.amount_cents) from payments.payments p
                                 where p.trip_id = x.id and p.state in ('matched', 'assigned')), 0)::integer as cents
          from (select distinct unnest(v_touched || v_gone) as id) x) s
    where t.id = s.id and coalesce(t.taken_cents, 0) <> s.cents;

    delete from trips.rerun_queue q where q.vehicle_id = p_vehicle and q.day = p_day;
    select e into v_last from jsonb_array_elements(p_trips) e order by (e ->> 'started_at')::timestamptz desc limit 1;
    if v_bounded and v_last ->> 'reason' = 'gap' and p_day + 1 <= core.operating_day(now()) then
        insert into trips.rerun_queue as q (vehicle_id, day, late_from, day_bounded)
        values (p_vehicle, p_day + 1, (v_last ->> 'started_at')::timestamptz, true)
        on conflict (vehicle_id, day) do update
            set late_from = least(q.late_from, excluded.late_from), revision = q.revision + 1, touched_at = now(),
                day_bounded = q.day_bounded and excluded.day_bounded;
    end if;
    perform audit.record(null, v_tenant, 'trips.rerun_applied',
                         jsonb_build_object('vehicle', p_vehicle, 'day', p_day, 'from', p_from_at, 'until', p_until,
                                            'written', v_written, 'deleted', v_deleted, 'kept_referenced', v_kept_ref,
                                            'rematched', v_rematched, 'from_unmatched', v_from_unmatched,
                                            'unmatched', v_unmatched, 'moved', v_moved, 'excursions', v_x.written));
    return query select v_written, v_deleted, v_kept_ref, v_rematched, v_unmatched, v_moved;
end $$;
