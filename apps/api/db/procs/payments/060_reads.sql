drop function if exists payments.unmatched_list(uuid, uuid, integer);
drop function if exists payments.hesabu(uuid, uuid, date);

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

-- payments.unmatched_list: one page of the money that has not found a trip.
-- Callers: rada_api.
-- Parameters: p_actor, p_tenant (null means every tenant, which needs staff customer_billing_edit), p_limit (held to
-- 1..500), p_offset (a whole number from 0), p_q (up to 32 characters: any part of the M-Pesa code, the account
-- reference or the plate).
-- Raises: as payments.unmatched_access, and RD400 filter_invalid.
-- Invariants: who reaches what is payments.unmatched_access.
create or replace function payments.unmatched_list(p_actor uuid, p_tenant uuid default null,
                                                   p_limit integer default 100, p_offset integer default 0,
                                                   p_q text default null)
returns setof payments.payment_t
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
begin
    perform payments.unmatched_access(p_actor, p_tenant);
    return query
        select (payments.payment_row(p.id)).*
        from payments.unmatched_matching(p_tenant, core.search_term(p_q, 32),
                                         greatest(1, least(coalesce(p_limit, 100), 500)),
                                         core.page_offset(jsonb_build_object('offset', coalesce(p_offset, 0)))) p
        order by p.trans_time desc, p.id;
end $$;

-- payments.hesabu: the day's reckoning, one row per vehicle. The screen the owner opens first.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_day, p_limit (held to 1..500, null for every vehicle),
-- p_offset (a whole number from 0), p_q (up to 32 characters: any part of the plate).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off;
-- RD400 filter_invalid.
-- Invariants: what each figure means, and which vehicles are listed, is payments.hesabu_matching. A member limited to
-- some vehicles reads only those.
create or replace function payments.hesabu(p_actor uuid, p_tenant uuid, p_day date, p_limit integer default null,
                                           p_offset integer default 0, p_q text default null)
returns table(vehicle_id uuid, plate text, trips integer, expected_cents bigint, mpesa_cents bigint,
              cash_cents bigint, variance_cents bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_m tenancy.membership_t;
    v_limit integer;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'payments_view');
    perform billing.require_feature(p_tenant, 'payments');
    if p_limit is not null then
        v_limit := greatest(1, least(p_limit, 500));
    end if;
    return query
        select h.*
        from payments.hesabu_matching(p_tenant, p_day, v_m.vehicle_scope, core.search_term(p_q, 32), v_limit,
                                      core.page_offset(jsonb_build_object('offset', coalesce(p_offset, 0)))) h;
end $$;
