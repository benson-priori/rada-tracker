-- payments.hesabu_count: how many vehicles the day's reckoning lists for a search, so a screen can offer every page.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_day, p_q: as payments.hesabu.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off;
-- RD400 filter_invalid.
-- Invariants: read-only. A member limited to some vehicles counts only those.
create or replace function payments.hesabu_count(p_actor uuid, p_tenant uuid, p_day date, p_q text default null)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'payments_view');
    perform billing.require_feature(p_tenant, 'payments');

    return (select count(*)
            from payments.hesabu_matching(p_tenant, p_day, v_m.vehicle_scope, core.search_term(p_q, 32)));
end $$;
