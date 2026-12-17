-- reports.day_summary: one operating day per vehicle, for the owner app's home screen.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_day (an operating day; null is today).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off;
-- RD400 range_invalid.
-- Invariants: the vehicles are reports.scope_vehicles for that day, by plate, so a scoped member sees only their
-- plates and a fleet figure is the sum of its rows. trips_done counts the day's closed paid runs
-- (trips.is_paid_run, a kind of run, not money received: a run is done before its money arrives), the trips hesabu
-- and reports.vehicle_days count; trip_distance_m and trip_duration_s are
-- those runs' own distance and driving time, so an average or a per-trip figure divides like by like. A live trip
-- is not done yet. km_m is everything the vehicle drove in the day, on a trip or not, and mpesa_cents its M-Pesa,
-- both reports.vehicle_day_figures' own; mpesa_linked says a till or paybill was in force at some time in the day.
-- Both M-Pesa columns are null unless payments.sees_money, like every money figure of the reports. Read only.
drop function if exists reports.day_summary(uuid, uuid, date);
create or replace function reports.day_summary(p_actor uuid, p_tenant uuid, p_day date default null)
returns table(vehicle_id uuid, plate text, trips_done integer, trip_distance_m bigint, trip_duration_s bigint,
              km_m bigint, mpesa_linked boolean, mpesa_cents bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, reports
as $$
#variable_conflict use_column
declare
    v_m tenancy.membership_t;
    v_day date;
    v_from timestamptz;
    v_to timestamptz;
    v_money boolean;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform billing.require_feature(p_tenant, 'reports');
    select r.to_day into v_day from reports.day_range(p_day, 1) r;
    select b.start_at, b.end_at into v_from, v_to from core.operating_day_bounds(v_day) b;
    v_money := payments.sees_money(v_m);
    return query
        with s as (
            select x.vehicle_id, x.plate from reports.scope_vehicles(v_m, v_day, v_day) x
        ), runs as (
            select t.vehicle_id, count(*)::integer as n, sum(coalesce(t.distance_m, 0))::bigint as m,
                   sum(extract(epoch from t.ended_at - t.started_at))::bigint as secs
            from trips.trips t
            where t.tenant_id = p_tenant and t.operating_day = v_day and t.status <> 'live'
              and trips.is_paid_run(t.close_reason) and t.vehicle_id in (select s.vehicle_id from s)
            group by t.vehicle_id
        ), figures as (
            select f.vehicle_id, f.km_m, f.mpesa_cents
            from reports.vehicle_day_figures(p_tenant, array(select s.vehicle_id from s), v_day, v_day) f
        )
        select s.vehicle_id, s.plate, coalesce(r.n, 0), coalesce(r.m, 0), coalesce(r.secs, 0), f.km_m,
               case when v_money then exists (
                   select 1 from fleet.vehicle_payment_targets g
                   where g.vehicle_id = s.vehicle_id and g.effective_from < v_to
                     and (g.effective_to is null or g.effective_to > v_from)) end,
               case when v_money then f.mpesa_cents end
        from s
        left join runs r on r.vehicle_id = s.vehicle_id
        join figures f on f.vehicle_id = s.vehicle_id
        order by s.plate;
end $$;
