-- tenancy.ownership_transfer_cancel: the current owner, the target or staff stop an open transfer.
-- Callers: rada_api.
-- Parameters: p_actor, p_transfer.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 transfer_not_found.
-- Invariants: a transfer the actor is not a party to is answered exactly like one that does not exist, so a
-- transfer id cannot be probed; staff with customers_edit may cancel any. False when the transfer is no longer
-- open (a retry); runs under bypass because the target need not be a member; audited.
create or replace function tenancy.ownership_transfer_cancel(p_actor uuid, p_transfer uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_x tenancy.ownership_transfers;
begin
    perform identity.actor_kind(p_actor);
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into v_x from tenancy.ownership_transfers x where x.id = p_transfer for update;
    if v_x.id is null
       or (p_actor not in (v_x.from_user, v_x.to_user) and not identity.staff_has(p_actor, 'customers_edit')) then
        raise exception 'no transfer with that id for you' using errcode = 'RD404', hint = 'transfer_not_found';
    end if;
    if v_x.status not in ('started', 'accepted', 'confirmed') then
        return false;
    end if;
    update tenancy.ownership_transfers x set status = 'cancelled', cancelled_at = now() where x.id = p_transfer;
    perform audit.record(p_actor, v_x.tenant_id, 'tenancy.transfer_cancelled',
                         jsonb_build_object('transfer_id', p_transfer, 'was', v_x.status));
    return true;
end $$;
