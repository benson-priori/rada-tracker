-- fleet.vehicle_for_imei: the vehicle a device was on at an instant, for the trip engine.
-- Callers: rada_worker.
-- Parameters: p_imei, p_at (default now()).
-- Raises: nothing.
-- Invariants: zero rows when the device was not linked then. This is why the link is effective-dated: a packet
-- replayed from last week must land on the vehicle that carried the device last week, not on today's.
-- The read lifts RLS because the worker has no tenant context; the answer carries the tenant so the caller can
-- set one.
create or replace function fleet.vehicle_for_imei(p_imei text, p_at timestamptz default null)
returns table(vehicle_id uuid, tenant_id uuid, plate text)
language plpgsql stable
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_at timestamptz := coalesce(p_at, now());
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select v.id, v.tenant_id, v.plate
        from fleet.vehicle_devices d
        join fleet.vehicles v on v.id = d.vehicle_id
        where d.imei = p_imei and d.effective_from <= v_at and (d.effective_to is null or d.effective_to > v_at);
end $$;

-- fleet.vehicle_by_payment_target: the vehicle whose payment target matched a shortcode at an instant, for
-- matching payments.
-- Callers: rada_worker.
-- Parameters: p_shortcode (the till or paybill number as the gateway reported it), p_account_ref (null for a
-- till), p_at (default now()).
-- Raises: nothing.
-- Invariants: a till matches on the shortcode alone; a paybill matches on the shortcode and the account
-- reference, compared case-insensitively after trimming, because an account reference is typed by a passenger.
-- Zero rows when nothing matched, which is how a payment becomes unmatched rather than an error.
create or replace function fleet.vehicle_by_payment_target(p_shortcode text, p_account_ref text default null,
                                                           p_at timestamptz default null)
returns table(vehicle_id uuid, tenant_id uuid, plate text)
language plpgsql stable
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_at timestamptz := coalesce(p_at, now());
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select v.id, v.tenant_id, v.plate
        from fleet.vehicle_payment_targets t
        join fleet.vehicles v on v.id = t.vehicle_id
        where t.effective_from <= v_at and (t.effective_to is null or t.effective_to > v_at)
          and ((p_account_ref is null and t.kind = 'till' and t.till = p_shortcode)
            or (p_account_ref is not null and t.kind = 'paybill' and t.paybill = p_shortcode
                and upper(btrim(t.account_ref)) = upper(btrim(p_account_ref))));
end $$;

-- fleet.zone_set_for_engine: a tenant's published geometry as one row, so the engine reads it in one call.
-- Callers: rada_worker.
-- Parameters: p_tenant.
-- Raises: nothing.
-- Invariants: zero rows when the tenant has never published; zones is a JSON array of
-- {"id", "name", "aliases", "lat", "lon", "radius_m", "main", "kind"}, where aliases are its other names, so a trip
-- open while it was renamed still knows it, and kind is terminus, stage, night, garage, car_wash
-- or fuel (0062), so the engine can end a run that enters a service place as that kind of noise; routes is the
-- set's learned routes (fleet.zone_routes_json),
-- and version is what a trip records so it stays explainable.
do $$ begin
    if pg_get_function_result(to_regprocedure('fleet.zone_set_for_engine(uuid)')) not like '%routes%' then
        drop function fleet.zone_set_for_engine(uuid);
    end if;
end $$;
create or replace function fleet.zone_set_for_engine(p_tenant uuid)
returns table(zone_set_id uuid, version integer, zones jsonb, routes jsonb)
language plpgsql stable
security definer set search_path = pg_catalog, fleet
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select s.id, s.version,
               coalesce((select jsonb_agg(jsonb_build_object('id', z.id, 'name', z.name, 'aliases', z.aliases,
                                                             'lat', z.lat, 'lon', z.lon,
                                                             'radius_m', z.radius_m, 'main', z.main,
                                                             'kind', z.kind)
                                          order by z.main desc, z.name)
                         from fleet.zones z where z.zone_set_id = s.id), '[]'::jsonb),
               fleet.zone_routes_json(s.id)
        from fleet.zone_sets s
        where s.tenant_id = p_tenant and s.status = 'published'
        order by s.version desc
        limit 1;
end $$;
