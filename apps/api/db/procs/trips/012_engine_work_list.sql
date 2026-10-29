-- trips.engine_work_list: the vehicles whose trip engine has positions to consume, the one served longest ago first.
-- Callers: rada_worker.
-- Parameters: p_limit (1..1000).
-- Raises: RD400 limit_invalid.
-- Invariants: one row per active vehicle of an active tenant, for its earliest device link holding an
-- unquarantined position after the engine's cursor. imei is that link's device; after is exclusive, the cursor or
-- the link's start less 1 microsecond, whichever is later (a vehicle the engine has never seen has no cursor);
-- until is the link's end, null while it is current. So a device moved to another vehicle never feeds the old one,
-- and a position exactly at until belongs to the next vehicle. Ordered by engine_states.updated_at with no state
-- first, so every vehicle is served in turn and one long backlog cannot starve the rest. A link is dropped before
-- any probe when it ended at or before after, or when its device's latest report is no newer than after (latest
-- never moves backwards); the current link of a device whose latest report is quarantined is dropped too, so its
-- earlier clean rows wait for a clean report rather than every call scanning the quarantined ones. Each remaining
-- link costs one probe on the (imei, time) prefix of positions_dedupe, so the cost follows the fleet, not the
-- position history. Read only and unlocked: two workers may list the same vehicle, and engine_apply's row lock and
-- repeat rule keep that correct. Lifts RLS because the engine works vehicle by vehicle across tenants.
create or replace function trips.engine_work_list(p_limit integer default 100)
returns table(vehicle_id uuid, tenant_id uuid, imei text, after timestamptz, until timestamptz)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'limit out of range' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    return query
        with links as materialized (
            select v.id as link_vehicle, v.tenant_id as link_tenant, vd.imei as link_imei,
                   vd.effective_from as link_from, w.after_time as link_after, vd.effective_to as link_until,
                   s.updated_at as served_at
            from fleet.vehicles v
            join tenancy.tenants t on t.id = v.tenant_id and t.status = 'active'
            join fleet.vehicle_devices vd on vd.vehicle_id = v.id
            left join trips.engine_states s on s.vehicle_id = v.id
            cross join lateral (
                select greatest(s.cursor_time, vd.effective_from - interval '1 microsecond') as after_time
            ) w
            join telemetry.latest l on l.imei = vd.imei and l.time > w.after_time
            where v.status = 'active'
              and (vd.effective_to is null or vd.effective_to > w.after_time)
              and (vd.effective_to is not null or not l.quarantined)
        ),
        firsts as (
            select distinct on (k.link_vehicle) k.link_vehicle, k.link_tenant, k.link_imei, k.link_after,
                   k.link_until, k.served_at
            from links k
            cross join lateral (
                select 1
                from telemetry.positions p
                where p.imei = k.link_imei and p.time > k.link_after
                  and p.time < coalesce(k.link_until, 'infinity'::timestamptz) and not p.quarantined
                limit 1
            ) hit
            order by k.link_vehicle, k.link_from
        )
        select f.link_vehicle, f.link_tenant, f.link_imei, f.link_after, f.link_until
        from firsts f
        order by f.served_at nulls first, f.link_vehicle
        limit p_limit;
end $$;
