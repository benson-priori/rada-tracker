-- tenancy.ownership_transfer_accept: the target accepts; the transfer completes if staff already confirmed.
-- Callers: rada_api (the app asserts step-up).
-- Parameters: p_actor (the target user), p_transfer.
-- Raises: RD403 actor_unknown, actor_disabled, tenant_inactive; RD404 transfer_not_found (unknown, or not
-- addressed to the actor); RD409 transfer_state, transfer_expired.
-- Invariants: runs under bypass because the target need not be a member yet; accepting twice is refused by the
-- state check, so a retry after a lost connection is safe; audited.
create or replace function tenancy.ownership_transfer_accept(p_actor uuid, p_transfer uuid)
returns tenancy.transfer_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_x tenancy.ownership_transfers;
begin
    perform identity.actor_kind(p_actor);
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into v_x from tenancy.ownership_transfers x
    where x.id = p_transfer and x.to_user = p_actor for update;
    if v_x.id is null then
        raise exception 'no transfer addressed to you' using errcode = 'RD404', hint = 'transfer_not_found';
    end if;
    if v_x.status not in ('started', 'confirmed') then
        raise exception 'transfer is %', v_x.status using errcode = 'RD409', hint = 'transfer_state';
    end if;
    if v_x.expires_at <= now() then
        raise exception 'transfer has expired' using errcode = 'RD409', hint = 'transfer_expired';
    end if;
    if not exists (select 1 from tenancy.tenants t where t.id = v_x.tenant_id and t.status = 'active') then
        raise exception 'tenant is not active' using errcode = 'RD403', hint = 'tenant_inactive';
    end if;
    update tenancy.ownership_transfers x
    set status = case when v_x.status = 'confirmed' then 'confirmed' else 'accepted' end, accepted_at = now()
    where x.id = p_transfer;
    perform audit.record(p_actor, v_x.tenant_id, 'tenancy.transfer_accepted',
                         jsonb_build_object('transfer_id', p_transfer));
    if v_x.status = 'confirmed' then
        perform tenancy.transfer_complete(p_actor, p_transfer);
    end if;
    return tenancy.transfer_row(p_transfer);
end $$;
