-- payments.list_for_day: the money of one operating day, for the owner.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_day, p_vehicle (null means every vehicle in
-- scope).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off.
-- Invariants: scope-aware like every vehicle read, and a payment that belongs to no tenant never appears here;
-- staff see those through payments.unmatched_list.
create or replace function payments.list_for_day(p_actor uuid, p_tenant uuid, p_day date, p_vehicle uuid default null)
returns setof payments.payment_t
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'payments_view');
    perform billing.require_feature(p_tenant, 'payments');
    return query
        select (payments.payment_row(p.id)).*
        from payments.payments p
        left join fleet.vehicles v on v.id = p.vehicle_id
        where p.tenant_id = p_tenant and p.operating_day = p_day
          and (p_vehicle is null or p.vehicle_id = p_vehicle)
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        order by p.trans_time desc;
end $$;

-- payments.unmatched_list: money that has not found a trip.
-- Callers: rada_api.
-- Parameters: p_actor, p_tenant (null means every tenant, which needs staff customer_billing_edit), p_limit.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, not_staff,
-- feature_off (the tenant path only).
-- Invariants: with a tenant, a member with payments_assign and no vehicle_scope sees the unmatched payments that
-- resolved to their tenant, while the tenant's package has payments; a member limited to some vehicles is
-- permission_denied, because reconciling money nobody has placed is the owner's and the unscoped manager's work
-- (user decision 2026-10-23), and the refusal speaks only of their own membership. Without a tenant, staff see
-- every unmatched payment including those with no tenant at all, which is where a wrong shortcode lands and where
-- somebody has to look; that path is never gated by a package.
create or replace function payments.unmatched_list(p_actor uuid, p_tenant uuid default null,
                                                   p_limit integer default 100)
returns setof payments.payment_t
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
begin
    if p_tenant is null then
        perform identity.assert_staff(p_actor, 'customer_billing_edit');
    elsif (tenancy.assert_member(p_actor, p_tenant, 'payments_assign')).vehicle_scope is not null then
        raise exception 'a member limited to some vehicles cannot handle unmatched money'
            using errcode = 'RD403', hint = 'permission_denied';
    else
        perform billing.require_feature(p_tenant, 'payments');
    end if;
    return query
        select (payments.payment_row(p.id)).*
        from payments.payments p
        where p.state = 'unmatched' and (p_tenant is null or p.tenant_id = p_tenant)
        order by p.trans_time desc
        limit greatest(1, least(coalesce(p_limit, 100), 500));
end $$;

-- payments.hesabu: the day's reckoning, one row per vehicle. The screen the owner opens first.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_day.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off.
-- Invariants: one query, and it never guesses. expected_cents is the sum of the published medians for the
-- trips of the day, counting zero for a trip whose route has no published median, so a quiet cell lowers the
-- expectation rather than inventing one. trips are the day's paid runs (trips.is_paid_run). mpesa_cents and
-- cash_cents are payments.vehicle_day_takings, the rule the reports share: money that reached the vehicle's till is
-- the vehicle's whether or not a trip was found for it, so a dead tracker cannot take a day's fares off the number,
-- and a trip that crosses 03:00 keeps its fares on the day its trip and expectation are. variance is mpesa plus
-- cash minus expected, so a negative number is money missing against expectation, which is the only question this
-- screen exists to answer. A vehicle is listed when it is active now or has a figure that day (a paid run, M-Pesa
-- or a hand-in), so selling or retiring a vehicle never changes a past day's reckoning.
create or replace function payments.hesabu(p_actor uuid, p_tenant uuid, p_day date)
returns table(vehicle_id uuid, plate text, trips integer, expected_cents bigint, mpesa_cents bigint,
              cash_cents bigint, variance_cents bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'payments_view');
    perform billing.require_feature(p_tenant, 'payments');
    return query
        with vehicles as (
            select v.id, v.plate, v.status from fleet.vehicles v
            where v.tenant_id = p_tenant
              and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        ), day_trips as (
            select t.vehicle_id, count(*)::integer as n, coalesce(sum(t.expected_cents), 0)::bigint as expected
            from trips.trips t
            where t.tenant_id = p_tenant and t.operating_day = p_day and trips.is_paid_run(t.close_reason)
            group by t.vehicle_id
        ), day_takings as (
            select k.vehicle_id, k.mpesa_cents, k.cash_cents
            from payments.vehicle_day_takings(p_tenant, p_day, p_day) k
        )
        select v.id, v.plate, coalesce(dt.n, 0), coalesce(dt.expected, 0), coalesce(dk.mpesa_cents, 0),
               coalesce(dk.cash_cents, 0),
               coalesce(dk.mpesa_cents, 0) + coalesce(dk.cash_cents, 0) - coalesce(dt.expected, 0)
        from vehicles v
        left join day_trips dt on dt.vehicle_id = v.id
        left join day_takings dk on dk.vehicle_id = v.id
        where v.status = 'active' or dt.vehicle_id is not null or dk.vehicle_id is not null
        order by v.plate;
end $$;
