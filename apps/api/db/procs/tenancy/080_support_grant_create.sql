-- tenancy.support_grant_create: the owner lets Rada support read the tenant for a bounded time.
-- Callers: rada_api (the app asserts step-up).
-- Parameters: p_actor (support_grant), p_tenant, p_until (now to now + 24 h).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 until_invalid.
-- Invariants: one active grant per tenant (support_grants_one_active); a second call extends the same grant id,
-- so a retry is safe; audited.
create or replace function tenancy.support_grant_create(p_actor uuid, p_tenant uuid, p_until timestamptz)
returns table(grant_id uuid, until timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_id uuid;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'support_grant');
    if p_until is null or p_until <= now() or p_until > now() + interval '24 hours' then
        raise exception 'grant end must be within the next 24 hours' using errcode = 'RD400', hint = 'until_invalid';
    end if;
    select g.id into v_id from tenancy.support_grants g
    where g.tenant_id = p_tenant and g.ended_at is null for update;
    if v_id is null then
        insert into tenancy.support_grants(tenant_id, granted_by, until) values (p_tenant, p_actor, p_until)
        returning id into v_id;
    else
        update tenancy.support_grants g set until = p_until where g.id = v_id;
    end if;
    perform audit.record(p_actor, p_tenant, 'tenancy.support_grant_created',
                         jsonb_build_object('grant_id', v_id, 'until', p_until));
    return query select v_id, p_until;
end $$;
