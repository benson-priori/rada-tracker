-- trips.job_engine_behind: tell staff when a vehicle's trip engine has fallen behind its positions.
-- Callers: rada_worker, every few minutes (repeated while a call returns raised = p_limit).
-- Parameters: p_behind_for (10 minutes..24 hours); p_limit (1..1000 alerts per call).
-- Returns raised (new alerts), behind (vehicles behind now, alerted before or not) and cleared (vehicles whose
-- engine has caught up since their alert).
-- Raises: RD400 window_invalid, limit_invalid.
-- Invariants:
--  1. A vehicle is behind when it is active, its tenant is active, it has a trips.engine_states row, and the first
--     unquarantined position the engine has still to consume was received more than p_behind_for ago. Those are
--     the positions engine_work_list hands the engine: on the earliest device link holding one after the cursor (or
--     the link's start), never on the current link of a device whose latest report is quarantined, which the engine
--     waits on by design. Received time, not fix time, so a tracker's old buffer uploaded now is fresh work.
--  2. One alert per stall: behind_alerted_at is set only where it was null, in the statement that decides to raise,
--     so two runs cannot both raise for one stall. A vehicle no longer behind has it cleared, so its next stall
--     raises again. updated_at is never touched, so the work list's order stays the engine's.
--  3. The alert is core.security_alert('trip_engine_behind', 'high', ...), which texts staff and writes the audit
--     record; the payload names the vehicle, tenant, plate, cursor, when the waiting position was received and the
--     engine version, never a position. Oldest wait first.
--  4. One probe per link on the (imei, time) prefix of positions_dedupe, so the cost follows the fleet.
create or replace function trips.job_engine_behind(p_behind_for interval default interval '30 minutes',
                                                   p_limit integer default 100)
returns table(raised integer, behind integer, cleared integer)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_b record;
    v_behind uuid[] := '{}';
begin
    if p_behind_for is null or p_behind_for not between interval '10 minutes' and interval '24 hours' then
        raise exception 'behind for 10 minutes to 24 hours' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'the limit is 1..1000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    raised := 0;
    behind := 0;
    cleared := 0;

    for v_b in
        with links as materialized (
            select s.vehicle_id, v.tenant_id, v.plate, s.cursor_time, s.engine_version, s.behind_alerted_at,
                   vd.imei, vd.effective_from, vd.effective_to, w.after_time
            from trips.engine_states s
            join fleet.vehicles v on v.id = s.vehicle_id and v.status = 'active'
            join tenancy.tenants t on t.id = v.tenant_id and t.status = 'active'
            join fleet.vehicle_devices vd on vd.vehicle_id = v.id
            cross join lateral (
                select greatest(s.cursor_time, vd.effective_from - interval '1 microsecond') as after_time
            ) w
            join telemetry.latest l on l.imei = vd.imei and l.time > w.after_time
            where (vd.effective_to is null or vd.effective_to > w.after_time)
              and (vd.effective_to is not null or not l.quarantined)
        ), waiting as (
            select distinct on (k.vehicle_id) k.vehicle_id, k.tenant_id, k.plate, k.cursor_time, k.engine_version,
                   k.behind_alerted_at, f.received_at as waiting_since
            from links k
            cross join lateral (
                select p.received_at
                from telemetry.positions p
                where p.imei = k.imei and p.time > k.after_time
                  and p.time < coalesce(k.effective_to, 'infinity'::timestamptz) and not p.quarantined
                order by p.time
                limit 1
            ) f
            order by k.vehicle_id, k.effective_from
        )
        select * from waiting
        where waiting_since < now() - p_behind_for
        order by waiting_since, vehicle_id
    loop
        behind := behind + 1;
        v_behind := v_behind || v_b.vehicle_id;
        continue when v_b.behind_alerted_at is not null or raised >= p_limit;
        update trips.engine_states s set behind_alerted_at = now()
        where s.vehicle_id = v_b.vehicle_id and s.behind_alerted_at is null;
        if found then
            perform core.security_alert('trip_engine_behind', 'high', 'Trip engine behind on ' || v_b.plate,
                                        jsonb_build_object('vehicle_id', v_b.vehicle_id, 'tenant_id', v_b.tenant_id,
                                                           'plate', v_b.plate, 'cursor_at', v_b.cursor_time,
                                                           'waiting_since', v_b.waiting_since,
                                                           'engine_version', v_b.engine_version));
            raised := raised + 1;
        end if;
    end loop;

    update trips.engine_states s set behind_alerted_at = null
    where s.behind_alerted_at is not null and s.vehicle_id <> all (v_behind);
    get diagnostics cleared = row_count;
    return next;
end $$;
