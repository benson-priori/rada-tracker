-- The km a vehicle drove, from its tracker's odometer (IO 16, metres), kept per operating day in trips.odometer_days.

-- trips.odometer_tally: the km of one tracker's readings over a span, per operating day.
-- Callers: trips.odometer_advance and trips.odometer_refill. Not granted; security invoker, so it runs with the
-- caller's rights and RLS context.
-- Parameters: p_imei, p_after (exclusive), p_to (inclusive), p_seed_at and p_seed_m (the reading the span continues
-- from; null when there is none).
-- Invariants: never a quarantined row, ordered by (time, seq). Over consecutive readings, an increase is credited to
-- the operating day of the later one; a decrease adds 0 and is counted; an increase faster than 150 km/h adds 0 and
-- is counted as an anomaly. That speed is judged over the gap or over 5 seconds, the trackers' reporting interval,
-- whichever is longer: the odometer is often credited a moment late, so two readings sent almost together can carry
-- several seconds of driving. The reading always moves to the new value. A position without a numeric IO 16 clears
-- the running reading, and the next reading restarts it and adds 0. Every reading touches its day's row, so a day
-- with readings and no travel reports 0 km from the odometer instead of falling back to GPS.
create or replace function trips.odometer_tally(p_imei text, p_after timestamptz, p_to timestamptz,
                                                p_seed_at timestamptz, p_seed_m bigint)
returns table(day date, km_m bigint, anomalies integer, decreases integer, first_at timestamptz, last_at timestamptz)
language sql stable
set search_path = pg_catalog
as $$
    with chain as (
        select p_seed_at as at, 0::bigint as seq, p_seed_m as odo, true as seed
        where p_seed_at is not null
        union all
        select p.time, p.seq, case when p.io ->> '16' ~ '^[0-9]{1,15}$' then (p.io ->> '16')::bigint end, false
        from telemetry.positions p
        where p.imei = p_imei and p.time > p_after and p.time <= p_to and not p.quarantined
    ), steps as (
        select c.at, c.odo, c.seed, c.odo - lag(c.odo) over w as delta,
               greatest(extract(epoch from c.at - lag(c.at) over w), 5) * 150000 / 3600 as most
        from chain c
        window w as (order by c.seed desc, c.at, c.seq)
    )
    select core.operating_day(s.at), coalesce(sum(s.delta) filter (where s.delta between 0 and s.most), 0)::bigint,
           (count(*) filter (where s.delta > s.most))::integer, (count(*) filter (where s.delta < 0))::integer,
           min(s.at), max(s.at)
    from steps s
    where not s.seed and s.odo is not null
    group by 1
$$;

-- trips.odometer_advance: add the km one engine batch consumed to its vehicle's operating days.
-- Callers: trips.engine_apply only, in its transaction and under its lock on the engine state. Not granted; security
-- invoker, so it runs with the caller's rights and RLS context.
-- Parameters: p_vehicle, p_tenant, p_after (the stored cursor time, exclusive; null when the engine has none), p_to
-- (the batch's new cursor time, inclusive).
-- Raises: nothing.
-- Invariants: the positions are the ones the batch consumed, read as engine_work_list and positions_since read
-- them: the device link covering p_to, after both the cursor and the link's start, before the link's end. Successive
-- batches cover disjoint time ranges, (p_after, p_to], so overlapping batches from two workers count each metre once,
-- and a late record behind the cursor is never read. The first reading under a link other than the stored one (a
-- device swap, or a device moved away and back) restarts the running reading.
create or replace function trips.odometer_advance(p_vehicle uuid, p_tenant uuid, p_after timestamptz, p_to timestamptz)
returns void
language plpgsql volatile
security invoker set search_path = pg_catalog, trips
as $$
declare
    v_link uuid;
    v_imei text;
    v_after timestamptz;
    v_at timestamptz;
    v_odo bigint;
    v_seed_at timestamptz;
    v_seed_m bigint;
begin
    select d.id, d.imei, greatest(coalesce(p_after, '-infinity'::timestamptz), d.effective_from - interval '1 microsecond')
    into v_link, v_imei, v_after
    from fleet.vehicle_devices d
    where d.vehicle_id = p_vehicle and d.effective_from <= p_to and (d.effective_to is null or d.effective_to > p_to);
    if v_link is null then
        return;
    end if;

    select s.odo_at, s.odo_m into v_seed_at, v_seed_m
    from trips.engine_states s
    where s.vehicle_id = p_vehicle and s.odo_link = v_link;

    insert into trips.odometer_days as o (tenant_id, operating_day, vehicle_id, km_m, anomalies, decreases,
                                          first_at, last_at)
    select p_tenant, t.day, p_vehicle, t.km_m, t.anomalies, t.decreases, t.first_at, t.last_at
    from trips.odometer_tally(v_imei, v_after, p_to, v_seed_at, v_seed_m) t
    on conflict on constraint odometer_days_pkey do update
        set km_m = o.km_m + excluded.km_m, anomalies = o.anomalies + excluded.anomalies,
            decreases = o.decreases + excluded.decreases, first_at = least(o.first_at, excluded.first_at),
            last_at = greatest(o.last_at, excluded.last_at), updated_at = now();

    select p.time, case when p.io ->> '16' ~ '^[0-9]{1,15}$' then (p.io ->> '16')::bigint end into v_at, v_odo
    from telemetry.positions p
    where p.imei = v_imei and p.time > v_after and p.time <= p_to and not p.quarantined
    order by p.time desc, p.seq desc
    limit 1;

    if v_at is not null then
        update trips.engine_states s
        set odo_link = case when v_odo is null then null else v_link end,
            odo_at = case when v_odo is null then null else v_at end,
            odo_m = v_odo
        where s.vehicle_id = p_vehicle;
    end if;
end $$;

-- trips.odometer_refill: count the km of past operating days again from the stored readings, for days from before the
-- odometer was counted, or counted in part.
-- Callers: an operator, as the owner; no role is granted it.
-- Parameters: p_from, p_to (operating days, both included), p_write (false only shows what would change).
-- Returns: one row per vehicle and day whose km differ, was_m null where the day had no row.
-- Raises: RD400 range_invalid for days out of order or more than 92 of them.
-- Invariants: a day the trip engine has not read past is left out, so the live count and this one never add to the
-- same day. A day is the sum over the device links in force on it, each continuing from that link's last reading
-- before the day. A day without readings is never touched.
create or replace function trips.odometer_refill(p_from date, p_to date, p_write boolean default false)
returns table(vehicle_id uuid, day date, was_m bigint, now_m bigint)
language plpgsql volatile
set search_path = pg_catalog
as $$
#variable_conflict use_column
begin
    if p_from is null or p_to is null or p_to < p_from or p_to - p_from >= 92 then
        raise exception 'the days must be in order and at most 92'
            using errcode = 'RD400', hint = 'range_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    return query
        with spans as (
            select l.tenant_id, l.vehicle_id, l.imei, l.effective_from, d::date as day,
                   greatest(b.start_at, l.effective_from) - interval '1 microsecond' as after,
                   least(b.end_at, l.effective_to) - interval '1 microsecond' as upto
            from generate_series(p_from, p_to, interval '1 day') d
            cross join lateral core.operating_day_bounds(d::date) b
            join fleet.vehicle_devices l on l.effective_from < b.end_at
                                         and (l.effective_to is null or l.effective_to > b.start_at)
            join trips.engine_states s on s.vehicle_id = l.vehicle_id and s.cursor_time >= b.end_at
        ), counted as (
            select x.tenant_id, x.vehicle_id, x.day, sum(t.km_m)::bigint as km_m, sum(t.anomalies)::integer as anomalies,
                   sum(t.decreases)::integer as decreases, min(t.first_at) as first_at, max(t.last_at) as last_at
            from spans x
            left join lateral (
                select p.time as at, case when p.io ->> '16' ~ '^[0-9]{1,15}$' then (p.io ->> '16')::bigint end as m
                from telemetry.positions p
                where p.imei = x.imei and p.time >= x.effective_from and p.time <= x.after and not p.quarantined
                order by p.time desc, p.seq desc
                limit 1) seed on true
            cross join lateral trips.odometer_tally(x.imei, x.after, x.upto,
                                                    case when seed.m is not null then seed.at end, seed.m) t
            where t.day = x.day
            group by x.tenant_id, x.vehicle_id, x.day
        ), changed as (
            select c.*, o.km_m as was_m
            from counted c
            left join trips.odometer_days o on o.tenant_id = c.tenant_id and o.operating_day = c.day
                                            and o.vehicle_id = c.vehicle_id
            where o.km_m is distinct from c.km_m
        ), written as (
            insert into trips.odometer_days as o (tenant_id, operating_day, vehicle_id, km_m, anomalies, decreases,
                                                  first_at, last_at)
            select c.tenant_id, c.day, c.vehicle_id, c.km_m, c.anomalies, c.decreases, c.first_at, c.last_at
            from changed c
            where p_write
            on conflict on constraint odometer_days_pkey do update
                set km_m = excluded.km_m, anomalies = excluded.anomalies, decreases = excluded.decreases,
                    first_at = excluded.first_at, last_at = excluded.last_at, updated_at = now()
            returning 1
        )
        select c.vehicle_id, c.day, c.was_m, c.km_m from changed c order by c.vehicle_id, c.day;
end $$;
