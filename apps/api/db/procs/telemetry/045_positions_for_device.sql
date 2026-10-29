-- telemetry.positions_for_device: positions of one device after a time cursor, for an actor-driven history view.
-- Callers: rada_api.
-- Parameters: p_actor, p_imei, p_since (null = from the beginning), p_limit (clamped to 1..5000).
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD400 imei_invalid; RD404 device_not_found.
-- Invariants: visibility and the RLS context come from telemetry.visible_device; ordered by (time, seq); when the
-- limit falls inside a group of rows sharing one time the whole group is returned, so a cursor on the last time
-- never skips a row; quarantined rows are included and flagged, unlike the worker's positions_since.
-- Uses the leading columns of the unique index positions_dedupe (imei, time, ...); asserted by EXPLAIN in pgTAP.
create or replace function telemetry.positions_for_device(p_actor uuid, p_imei text, p_since timestamptz,
                                                          p_limit integer default 500)
returns setof telemetry.position_t
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_after timestamptz := coalesce(p_since, '-infinity'::timestamptz);
    v_limit integer := greatest(1, least(coalesce(p_limit, 500), 5000));
    v_cut timestamptz;
begin
    perform telemetry.visible_device(p_actor, p_imei);
    select p.time into v_cut
    from telemetry.positions p
    where p.imei = p_imei and p.time > v_after
    order by p.time
    limit 1 offset v_limit - 1;
    if not found then
        v_cut := 'infinity'::timestamptz;
    end if;
    return query
        select p.seq, p.imei, p.time, p.received_at, p.lat, p.lon, p.alt, p.angle, p.sats, p.speed, p.priority,
               p.event_io, p.io, p.quarantined
        from telemetry.positions p
        where p.imei = p_imei and p.time > v_after and p.time <= v_cut
        order by p.time, p.seq;
end $$;
