-- telemetry.positions_since: positions of one device after a time cursor, for the trip engine.
-- Callers: rada_worker.
-- Parameters: p_imei, p_after_time (null = from the beginning), p_limit (clamped to 1..5000).
-- Raises: nothing.
-- Invariants: quarantined rows are never returned; ordered by (time, seq); when the limit falls inside a group
-- of rows sharing one time, the whole group is returned so a cursor on the last time never skips a row.
-- Uses the leading columns of the unique index positions_dedupe (imei, time, ...); asserted by EXPLAIN in pgTAP.
create or replace function telemetry.positions_since(p_imei text, p_after_time timestamptz, p_limit integer default 500)
returns setof telemetry.position_t
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_after timestamptz := coalesce(p_after_time, '-infinity'::timestamptz);
    v_limit integer := greatest(1, least(coalesce(p_limit, 500), 5000));
    v_cut timestamptz;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select p.time into v_cut
    from telemetry.positions p
    where p.imei = p_imei and p.time > v_after and not p.quarantined
    order by p.time
    limit 1 offset v_limit - 1;
    if not found then
        v_cut := 'infinity'::timestamptz;
    end if;
    return query
        select p.seq, p.imei, p.time, p.received_at, p.lat, p.lon, p.alt, p.angle, p.sats, p.speed, p.priority,
               p.event_io, p.io, p.quarantined
        from telemetry.positions p
        where p.imei = p_imei and p.time > v_after and p.time <= v_cut and not p.quarantined
        order by p.time, p.seq;
end $$;
