-- billing.subscription_change: a tenant's owner, or staff, choose the package the tenant is billed on (Q6, Q14, L2,
-- L3).
-- Callers: rada_api (members with billing_manage, after the API's step-up; staff with customer_package_edit).
-- Parameters: p_actor, p_tenant, p_package (an active package with terms in force now), p_version (the account's, as
-- billing.account_get returned it).
-- Returns: applies_on and the account's new version. applies_on is billing.change_applies_on's promise: today while
-- no billable period holds now (a trial, a skip, or before the first period), the next mark for an upgrade, otherwise
-- the next period start (3.6).
-- Raises: RD403 from identity.actor_kind, identity.assert_staff or tenancy.assert_member; RD404 account_not_found
-- (before the account opens), package_not_found (unknown or inactive); RD409 package_not_ready (no terms in force
-- now, PM-3), version_conflict, boundary_pending (from billing.change_applies_on: the run has yet to decide the
-- account's next boundary).
-- Invariants:
--  1. A choice is a billing.subscriptions row from now(), with its kind and applies_on frozen from
--     billing.change_applies_on. Each boundary bills the newest choice made by its 00:00, so a repeat replaces a
--     pending choice and a running period never changes. A downgrade waits for the next period (L3); the upgrade cut
--     at a mark is billing.job_issue_invoices's (billing.cut_due reads the frozen kind), never this procedure's.
--  2. Terms are never removed, so a package with terms in force now has terms at every later boundary.
--  3. Under the account's row lock and version, so two people choosing at once give one choice and one
--     version_conflict. Only this procedure moves the account's version; settling never does, so a payment never
--     makes a choice stale.
--  4. Audited with the previous choice, the new one, its kind and applies_on.
create or replace function billing.subscription_change(p_actor uuid, p_tenant uuid, p_package text,
                                                       p_version integer)
returns table(applies_on date, version integer)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_acc billing.accounts;
    v_was text;
    v_promise record;
    v_version integer;
begin
    if identity.actor_kind(p_actor) = 'staff' then
        perform identity.assert_staff(p_actor, 'customer_package_edit');
    else
        perform tenancy.assert_member(p_actor, p_tenant, 'billing_manage');
    end if;
    if not exists (select 1 from billing.packages k where k.code = p_package and k.active) then
        raise exception 'no active package %', p_package using errcode = 'RD404', hint = 'package_not_found';
    end if;
    if not exists (select 1 from billing.package_terms t where t.package_code = p_package and t.from_at <= now()) then
        raise exception 'package % has no terms in force yet', p_package
            using errcode = 'RD409', hint = 'package_not_ready';
    end if;
    select * into v_acc from billing.accounts a where a.tenant_id = p_tenant for update;
    if not found then
        raise exception 'no billing account yet' using errcode = 'RD404', hint = 'account_not_found';
    end if;
    if v_acc.version is distinct from p_version then
        raise exception 'the account changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;

    select * into v_promise from billing.change_applies_on(p_tenant, p_package, now());
    v_was := billing.subscription_at(p_tenant, now());
    insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
    values (p_tenant, now(), p_package, v_promise.kind, v_promise.applies_on, p_actor);
    update billing.accounts a set version = a.version + 1 where a.tenant_id = p_tenant
    returning a.version into v_version;

    perform audit.record(p_actor, p_tenant, 'billing.subscription_change', jsonb_build_object(
        'was', v_was, 'package', p_package, 'kind', v_promise.kind, 'applies_on', v_promise.applies_on));
    return query select v_promise.applies_on, v_version;
end $$;
