-- payments.sees_money: whether a reader sees money columns (internal), the one money property gate (Q11).
-- Callers: procedures only, after tenancy.assert_member: the reports; app's property gate on the trip money columns
-- (trips.trip_row's callers, trips.expected_for_route) is to use it too, after 0035.
-- Parameters: p_m (the membership from tenancy.assert_member).
-- Invariants: money needs the member's payments_view and the tenant's payments feature; without either the money
-- columns are null and every other column is unchanged, so a read is never refused for it. A null answer from
-- the feature check hides money: the gate fails closed.
create or replace function payments.sees_money(p_m tenancy.membership_t)
returns boolean
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    return tenancy.member_holds(p_m, 'payments_view')
           and coalesce(billing.feature_enabled((p_m).tenant_id, 'payments'), false);
end $$;
