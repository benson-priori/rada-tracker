-- alerts.list_for_tenant: a tenant's alerts, newest first, one page at a time.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_filter: status, kind, vehicle (uuid), since
-- (timestamp), before_at and before_id (both or neither: the last row of the previous page), limit (1..500,
-- default 100).
-- Raises: RD403 from tenancy.assert_member, then feature_off (the package lacks alerts); RD400 filter_invalid (an
-- unknown key, a mistyped or unparseable value, half a cursor, or a limit out of range).
-- Invariants: scope-aware like every vehicle read, so a scoped member sees alerts on plates in the scope and never
-- a fleet-wide one; a money kind (alerts.is_money_kind) is listed only when payments.sees_money, so a filter on
-- such a kind gives an empty page rather than a refusal; a kind the actor turned off for themselves
-- (alerts.muted_kinds) is left out the same way; the page is cut in the database by (raised_at, id), so the
-- cost follows the page, not the tenant's history.
create or replace function alerts.list_for_tenant(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}'::jsonb)
returns setof alerts.alert_t
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_m tenancy.membership_t;
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_vehicle uuid;
    v_since timestamptz;
    v_before_at timestamptz;
    v_before_id uuid;
    v_limit integer;
    v_money boolean;
    v_muted text[];
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    v_money := payments.sees_money(v_m);
    perform billing.require_feature(p_tenant, 'alerts');
    v_muted := alerts.muted_kinds(p_tenant, p_actor);
    if jsonb_typeof(v_f) <> 'object'
       or exists (select 1 from jsonb_object_keys(v_f) k
                  where k not in ('status', 'kind', 'vehicle', 'since', 'before_at', 'before_id', 'limit'))
       or exists (select 1 from jsonb_each(v_f) e
                  where (e.key <> 'limit' and jsonb_typeof(e.value) <> 'string')
                     or (e.key = 'limit' and jsonb_typeof(e.value) <> 'number'))
       or (v_f ? 'before_at') <> (v_f ? 'before_id') then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    begin
        v_vehicle := (v_f ->> 'vehicle')::uuid;
        v_since := (v_f ->> 'since')::timestamptz;
        v_before_at := (v_f ->> 'before_at')::timestamptz;
        v_before_id := (v_f ->> 'before_id')::uuid;
        v_limit := coalesce((v_f ->> 'limit')::integer, 100);
    exception when invalid_text_representation or invalid_datetime_format or datetime_field_overflow
                   or numeric_value_out_of_range then
        raise exception 'unparseable filter value' using errcode = 'RD400', hint = 'filter_invalid';
    end;
    if v_limit not between 1 and 500 then
        raise exception 'limit is 1 to 500' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    return query
        select r.*
        from alerts.alerts a
        left join fleet.vehicles v on v.id = a.vehicle_id
        cross join lateral alerts.alert_row(a) r
        where a.tenant_id = p_tenant
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
          and (v_money or not alerts.is_money_kind(a.kind))
          and not (a.kind = any(v_muted))
          and (v_f ->> 'status' is null or a.status = v_f ->> 'status')
          and (v_f ->> 'kind' is null or a.kind = v_f ->> 'kind')
          and (v_vehicle is null or a.vehicle_id = v_vehicle)
          and (v_since is null or a.raised_at >= v_since)
          and (v_before_at is null or (a.raised_at, a.id) < (v_before_at, v_before_id))
        order by a.raised_at desc, a.id desc
        limit v_limit;
end $$;
