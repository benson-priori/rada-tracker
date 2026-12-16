-- reports.export_rows: one page of trips for the CSV export (app writes the CSV, rada/reports/csv.py).
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view and export), p_tenant, p_to (the last operating day; null is today),
-- p_days (1 to 3660, counting p_to), p_after_started and p_after_trip (keyset: the last row's started_at and trip_id,
-- both or neither), p_limit (rows per page, 1 to 1000).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off;
-- RD400 range_invalid, cursor_invalid, limit_invalid.
-- Invariants: the trips that started within the range's operating-day bounds, in the member's vehicle scope (E1),
-- ordered by (started_at, trip_id), so successive pages return each trip once. Every call is audited
-- (reports.export) with the range, the cursor, the limit and the rows returned, a made-up cursor included (SEC-10).
-- expected_cents, taken_cents and payments (the trip's matched and assigned payments) are null unless
-- payments.sees_money; there is no phone, payer or reference column (E3).
create or replace function reports.export_rows(p_actor uuid, p_tenant uuid, p_to date default null,
                                               p_days integer default 1, p_after_started timestamptz default null,
                                               p_after_trip uuid default null, p_limit integer default 500)
returns setof reports.export_row_t
language plpgsql volatile
security definer set search_path = pg_catalog, reports
as $$
declare
    v_m tenancy.membership_t;
    v_from date;
    v_to date;
    v_start timestamptz;
    v_end timestamptz;
    v_money boolean;
    v_scope uuid[];
    v_after_started timestamptz;
    v_after_trip uuid;
    v_rows bigint;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform billing.require_feature(p_tenant, 'reports_csv');
    if not tenancy.member_holds(v_m, 'export') then
        raise exception 'permission export denied' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    select r.from_day, r.to_day into v_from, v_to from reports.day_range(p_to, p_days) r;
    if (p_after_started is null) <> (p_after_trip is null) then
        raise exception 'a cursor is the last row''s started_at and trip_id together'
            using errcode = 'RD400', hint = 'cursor_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'the limit is 1 to 1000 rows' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    v_start := (core.operating_day_bounds(v_from)).start_at;
    v_end := (core.operating_day_bounds(v_to)).end_at;
    v_money := payments.sees_money(v_m);
    if v_m.vehicle_scope is not null then
        v_scope := array(select v.id from fleet.vehicles v
                         where v.tenant_id = p_tenant and v.plate = any(v_m.vehicle_scope));
    end if;
    if p_after_started >= v_start then
        v_after_started := p_after_started;
        v_after_trip := p_after_trip;
    else
        v_after_started := v_start;
        v_after_trip := '00000000-0000-0000-0000-000000000000';
    end if;
    return query
        select t.id, t.operating_day, v.plate, t.started_at, t.ended_at, t.start_zone, t.end_zone, t.distance_m,
               t.duration_s,
               case when v_money then t.expected_cents end,
               case when v_money then coalesce(t.taken_cents, 0) end,
               case when v_money then (select count(*)::integer from payments.payments p
                                       where p.trip_id = t.id and p.state in ('matched', 'assigned')) end
        from (select t.* from trips.trips t
              where t.tenant_id = p_tenant
                and (t.started_at, t.id) > (v_after_started, v_after_trip)
                and t.started_at < v_end
                and (v_scope is null or t.vehicle_id = any(v_scope))
              order by t.started_at, t.id
              limit p_limit) t
        join fleet.vehicles v on v.id = t.vehicle_id
        order by t.started_at, t.id;
    get diagnostics v_rows = row_count;
    perform audit.record(p_actor, p_tenant, 'reports.export',
                         jsonb_build_object('from', v_from, 'to', v_to, 'after_started', p_after_started,
                                            'after_trip', p_after_trip, 'limit', p_limit, 'rows', v_rows));
end $$;
