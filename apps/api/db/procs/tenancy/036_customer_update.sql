-- tenancy.customer_update: staff edit a customer's details: the tenant name and the owner's name and email.
-- Callers: rada_api.
-- Parameters: p_actor (customers_edit), p_tenant, p_name (1..120), p_owner_name (1..120), p_owner_email (lower-case
-- and well formed; null or blank clears it, which the owner's phone then carries).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 tenant_not_found; RD400
-- name_invalid, email_invalid; RD409 email_in_use.
-- Invariants: the owner's phone is never touched (it is the sign-in identity; the owner changes it in the owner app);
-- the tenant and its owner change in one transaction; audited with before and after.
create or replace function tenancy.customer_update(
    p_actor uuid, p_tenant uuid, p_name text, p_owner_name text, p_owner_email text)
returns tenancy.tenant_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_old_name text;
    v_owner uuid;
    v_old_owner_name text;
    v_old_email text;
    v_email text := nullif(lower(btrim(p_owner_email)), '');
begin
    perform identity.assert_staff(p_actor, 'customers_edit');
    if p_name is null or length(btrim(p_name)) not between 1 and 120
       or p_owner_name is null or length(btrim(p_owner_name)) not between 1 and 120 then
        raise exception 'names must be 1..120 chars' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    if v_email is not null and not identity.email_ok(v_email) then
        raise exception 'email must be well formed' using errcode = 'RD400', hint = 'email_invalid';
    end if;
    select t.name into v_old_name from tenancy.tenants t where t.id = p_tenant for update;
    if not found then
        raise exception 'unknown tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    select m.user_id into v_owner from tenancy.memberships m
    where m.tenant_id = p_tenant and m.role = 'owner' and m.status = 'active';
    select u.name, u.email into v_old_owner_name, v_old_email from identity.users u where u.id = v_owner for update;
    begin
        update identity.users u set name = btrim(p_owner_name), email = v_email, updated_at = now() where u.id = v_owner;
    exception when unique_violation then
        raise exception 'email already registered' using errcode = 'RD409', hint = 'email_in_use';
    end;
    update tenancy.tenants t set name = btrim(p_name), updated_at = now() where t.id = p_tenant;
    perform audit.record(p_actor, p_tenant, 'tenancy.customer_updated', jsonb_build_object(
        'owner', v_owner,
        'before', jsonb_build_object('name', v_old_name, 'owner_name', v_old_owner_name, 'owner_email', v_old_email),
        'after', jsonb_build_object('name', btrim(p_name), 'owner_name', btrim(p_owner_name), 'owner_email', v_email)));
    return tenancy.tenant_row(p_tenant);
end $$;
