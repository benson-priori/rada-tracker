-- tenancy.ownership_transfer_start: the owner proposes to hand the tenant to another owner user.
-- Callers: rada_api (the app asserts step-up and refuses during the cooling period).
-- Parameters: p_actor (the owner, ownership_transfer), p_tenant, p_to_user (an active owner user).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 self_transfer; RD404 user_unknown; RD409 transfer_open, not_the_owner.
-- Invariants: only the current owner may start one (the permission alone is not enough); one open transfer per
-- tenant (transfers_one_open); it expires after 7 days; audited and announced on the outbox. Before the open
-- check, an open transfer of this tenant that has passed its expiry is cancelled (audited tenancy.transfer_expired)
-- so a stale one never blocks a new start.
create or replace function tenancy.ownership_transfer_start(p_actor uuid, p_tenant uuid, p_to_user uuid)
returns tenancy.transfer_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_m tenancy.membership_t;
    v_id uuid;
    v_expired record;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'ownership_transfer');
    if v_m.role <> 'owner' then
        raise exception 'only the owner transfers ownership' using errcode = 'RD409', hint = 'not_the_owner';
    end if;
    if p_to_user = p_actor then
        raise exception 'cannot transfer to yourself' using errcode = 'RD400', hint = 'self_transfer';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    if not exists (select 1 from identity.users u
                   where u.id = p_to_user and identity.holds_kind(u.id, array['owner_user']) and u.status = 'active') then
        raise exception 'target must be an active owner user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    perform set_config('app.bypass_rls', 'off', true);
    for v_expired in
        update tenancy.ownership_transfers x set status = 'cancelled', cancelled_at = now()
        where x.tenant_id = p_tenant and x.status in ('started', 'accepted', 'confirmed') and x.expires_at <= now()
        returning x.id
    loop
        perform audit.record(p_actor, p_tenant, 'tenancy.transfer_expired',
                             jsonb_build_object('transfer_id', v_expired.id));
    end loop;
    if exists (select 1 from tenancy.ownership_transfers x
               where x.tenant_id = p_tenant and x.status in ('started', 'accepted', 'confirmed')) then
        raise exception 'a transfer is already open' using errcode = 'RD409', hint = 'transfer_open';
    end if;
    insert into tenancy.ownership_transfers(tenant_id, from_user, to_user) values (p_tenant, p_actor, p_to_user)
    returning id into v_id;
    perform audit.record(p_actor, p_tenant, 'tenancy.transfer_started',
                         jsonb_build_object('transfer_id', v_id, 'to_user', p_to_user));
    perform core.events_append('tenant:' || p_tenant::text, 'tenancy.transfer_started',
                               jsonb_build_object('tenant_id', p_tenant, 'transfer_id', v_id,
                                                  'from_user', p_actor, 'to_user', p_to_user));
    return tenancy.transfer_row(v_id);
end $$;
