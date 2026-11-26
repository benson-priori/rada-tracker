-- tenancy.ownership_transfer_start_by_phone: the owner proposes to hand the tenant to the holder of a phone
-- number, creating that owner user when the number is new so the OTP path can reach it.
-- Callers: rada_api (sends the two start SMS; the app asserts step-up and no cooling).
-- Parameters: p_actor (the owner, ownership_transfer), p_tenant, p_phone (+254 and 9 digits).
-- Raises: everything tenancy.ownership_transfer_start raises (RD403 actor_unknown, actor_disabled, not_a_member,
-- tenant_inactive, permission_denied; RD400 self_transfer; RD404 user_unknown; RD409 transfer_open, not_the_owner);
-- plus RD400 phone_invalid; RD409 phone_in_use (the number belongs to a staff or technician user).
-- Invariants: the actor is checked as the current owner before the phone is resolved, so a non-owner can never
-- create a user row; the phone is resolved or the owner user created, then the existing start performs the start
-- and re-runs every check, so the checks are never duplicated here.
create or replace function tenancy.ownership_transfer_start_by_phone(p_actor uuid, p_tenant uuid, p_phone text)
returns tenancy.transfer_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_m tenancy.membership_t;
    v_user identity.users;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'ownership_transfer');
    if v_m.role <> 'owner' then
        raise exception 'only the owner transfers ownership' using errcode = 'RD409', hint = 'not_the_owner';
    end if;
    if not identity.phone_ok(p_phone) then
        raise exception 'phone must be +254 and 9 digits' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    select * into v_user from identity.users u where u.phone = p_phone;
    if v_user.id is not null and v_user.kind <> 'owner_user' then
        raise exception 'phone belongs to a non-customer user' using errcode = 'RD409', hint = 'phone_in_use';
    end if;
    if v_user.id is null then
        insert into identity.users(kind, phone) values ('owner_user', p_phone) returning * into v_user;
    end if;
    perform set_config('app.bypass_rls', 'off', true);
    return tenancy.ownership_transfer_start(p_actor, p_tenant, v_user.id);
end $$;
