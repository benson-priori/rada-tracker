-- tenancy.ownership_transfer_confirm: staff confirm the identity check; the transfer completes if the target
-- already accepted.
-- Callers: rada_api (the app asserts step-up).
-- Parameters: p_actor (customers_edit), p_transfer.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied, tenant_inactive;
-- RD404 transfer_not_found; RD409 transfer_state, transfer_expired.
-- Invariants: confirming twice is refused by the state check; the confirming staff id is kept on the row; audited.
create or replace function tenancy.ownership_transfer_confirm(p_actor uuid, p_transfer uuid)
returns tenancy.transfer_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_x tenancy.ownership_transfers;
begin
    perform identity.assert_staff(p_actor, 'customers_edit');
    select * into v_x from tenancy.ownership_transfers x where x.id = p_transfer for update;
    if v_x.id is null then
        raise exception 'unknown transfer' using errcode = 'RD404', hint = 'transfer_not_found';
    end if;
    if v_x.status not in ('started', 'accepted') then
        raise exception 'transfer is %', v_x.status using errcode = 'RD409', hint = 'transfer_state';
    end if;
    if v_x.expires_at <= now() then
        raise exception 'transfer has expired' using errcode = 'RD409', hint = 'transfer_expired';
    end if;
    if not exists (select 1 from tenancy.tenants t where t.id = v_x.tenant_id and t.status = 'active') then
        raise exception 'tenant is not active' using errcode = 'RD403', hint = 'tenant_inactive';
    end if;
    update tenancy.ownership_transfers x
    set status = case when v_x.status = 'accepted' then 'accepted' else 'confirmed' end,
        confirmed_by = p_actor, confirmed_at = now()
    where x.id = p_transfer;
    perform audit.record(p_actor, v_x.tenant_id, 'tenancy.transfer_confirmed',
                         jsonb_build_object('transfer_id', p_transfer));
    if v_x.status = 'accepted' then
        perform tenancy.transfer_complete(p_actor, p_transfer);
    end if;
    return tenancy.transfer_row(p_transfer);
end $$;
