-- trips.odometer_advance: add the km one engine batch consumed to its vehicle's operating days, from IO 16 (metres).
-- Callers: trips.engine_apply only, in its transaction and under its lock on the engine state. Not granted; security
-- invoker, so it runs with the caller's rights and RLS context.
-- Parameters: p_vehicle, p_tenant, p_after (the stored cursor time, exclusive; null when the engine has none), p_to
-- (the batch's new cursor time, inclusive).
-- Raises: nothing.
-- Invariants: the positions are the ones the batch consumed, read as engine_work_list and positions_since read
-- them: the device link covering p_to, after both the cursor and the link's start, before the link's end, never a
-- quarantined row, ordered by (time, seq). Successive batches cover disjoint time ranges, (p_after, p_to], so
-- overlapping batches from two workers count each metre once, and a late record behind the cursor is never read. Over consecutive readings, an
-- increase is credited to the operating day of the later one; a decrease adds 0 and is counted; an increase faster
-- than 150 km/h over its gap, or any increase over a zero gap, adds 0 and is counted as an anomaly; the reading
-- always moves to the new value. A position without a numeric IO 16 clears the running reading, and the next
-- reading restarts it and adds 0, as does the first reading under a link other than the stored one (a device swap,
-- or a device moved away and back). Every reading touches its day's row, so a day with readings and no travel
-- reports 0 km from the odometer instead of falling back to GPS.
create or replace function trips.odometer_advance(p_vehicle uuid, p_tenant uuid, p_after timestamptz, p_to timestamptz)
returns void
language plpgsql volatile
security invoker set search_path = pg_catalog, trips
as $$
declare
    v_link uuid;
    v_imei text;
    v_from timestamptz;
    v_until timestamptz;
    v_at timestamptz;
    v_odo bigint;
begin
    select d.id, d.imei, d.effective_from, d.effective_to into v_link, v_imei, v_from, v_until
    from fleet.vehicle_devices d
    where d.vehicle_id = p_vehicle and d.effective_from <= p_to and (d.effective_to is null or d.effective_to > p_to);
    if v_link is null then
        return;
    end if;

    with batch as (
        select p.time as at, p.seq,
               case when p.io ->> '16' ~ '^[0-9]{1,15}$' then (p.io ->> '16')::bigint end as odo
        from telemetry.positions p
        where p.imei = v_imei
          and p.time > greatest(coalesce(p_after, '-infinity'::timestamptz), v_from - interval '1 microsecond')
          and p.time <= p_to and p.time < coalesce(v_until, 'infinity'::timestamptz)
          and not p.quarantined
    ), chain as (
        select s.odo_at as at, 0::bigint as seq, s.odo_m as odo, true as stored
        from trips.engine_states s
        where s.vehicle_id = p_vehicle and s.odo_link = v_link
        union all
        select b.at, b.seq, b.odo, false from batch b
    ), steps as (
        select c.at, c.seq, c.odo, c.stored,
               c.odo - lag(c.odo) over w as delta,
               extract(epoch from c.at - lag(c.at) over w) as gap_s
        from chain c
        window w as (order by c.stored desc, c.at, c.seq)
    ), days as (
        select core.operating_day(st.at) as day,
               coalesce(sum(st.delta) filter (where st.delta > 0 and st.gap_s > 0
                                                and st.delta * 3600 <= st.gap_s * 150000), 0)::bigint as km,
               (count(*) filter (where st.delta > 0 and (st.gap_s <= 0 or st.delta * 3600 > st.gap_s * 150000)))::integer
                   as anomalies,
               (count(*) filter (where st.delta < 0))::integer as decreases,
               min(st.at) as first_at, max(st.at) as last_at
        from steps st
        where not st.stored and st.odo is not null
        group by 1
    ), written as (
        insert into trips.odometer_days as o (tenant_id, operating_day, vehicle_id, km_m, anomalies, decreases,
                                              first_at, last_at)
        select p_tenant, d.day, p_vehicle, d.km, d.anomalies, d.decreases, d.first_at, d.last_at from days d
        on conflict on constraint odometer_days_pkey do update
            set km_m = o.km_m + excluded.km_m, anomalies = o.anomalies + excluded.anomalies,
                decreases = o.decreases + excluded.decreases, first_at = least(o.first_at, excluded.first_at),
                last_at = greatest(o.last_at, excluded.last_at), updated_at = now()
        returning 1
    )
    select st.at, st.odo into v_at, v_odo
    from steps st
    where not st.stored
    order by st.at desc, st.seq desc
    limit 1;

    if v_at is not null then
        update trips.engine_states s
        set odo_link = case when v_odo is null then null else v_link end,
            odo_at = case when v_odo is null then null else v_at end,
            odo_m = v_odo
        where s.vehicle_id = p_vehicle;
    end if;
end $$;
