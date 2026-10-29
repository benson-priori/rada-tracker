-- billing.packages_list: the packages, for the app's package choice and the staff panel.
-- Callers: rada_api (any signed-in user; staff with packages_view see every package).
-- Parameters: p_actor.
-- Raises: RD403 actor_unknown, actor_disabled (identity.actor_kind).
-- Invariants: read-only, ordered by sort_order, then code. Anyone but staff with packages_view sees only active
-- packages with terms in force now (PM-3), so the app never offers one that subscription_change refuses as
-- package_not_ready. Platform tables only: the context is set to no tenant and no bypass, or staff's through
-- identity.assert_staff.
create or replace function billing.packages_list(p_actor uuid)
returns setof billing.package_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_all boolean;
begin
    v_all := identity.actor_kind(p_actor) = 'staff' and identity.staff_has(p_actor, 'packages_view');
    if v_all then
        perform identity.assert_staff(p_actor, 'packages_view');
    else
        perform set_config('app.bypass_rls', 'off', true);
        perform set_config('app.tenant_id', '', true);
    end if;
    return query
    select r.*
    from billing.packages p
    cross join lateral billing.package_row(p.code) r
    where v_all or (p.active and r.terms_from is not null)
    order by p.sort_order, p.code;
end $$;
