-- tenancy.transfer_complete: finish an ownership transfer once both the target accepted and staff confirmed.
-- Callers: procedures only (ownership_transfer_accept, ownership_transfer_confirm).
-- Parameters: p_actor (whoever supplied the last step, for the audit row), p_transfer.
-- Raises: nothing of its own.
-- Invariants: lifts tenant RLS at entry because the incoming owner need not be a member yet; the old owner
-- becomes manager before the target becomes owner, so memberships_one_owner never sees two owners; the target's
-- membership is created when missing; completion is recorded once (status completed) and announced on the outbox.
create or replace function tenancy.transfer_complete(p_actor uuid, p_transfer uuid)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_x tenancy.ownership_transfers;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into v_x from tenancy.ownership_transfers x where x.id = p_transfer;
    update tenancy.memberships m set role = 'manager', updated_at = now()
    where m.tenant_id = v_x.tenant_id and m.user_id = v_x.from_user and m.status = 'active';
    insert into tenancy.memberships(tenant_id, user_id, role) values (v_x.tenant_id, v_x.to_user, 'owner')
    on conflict (tenant_id, user_id) do update
        set role = 'owner', vehicle_scope = null, status = 'active', updated_at = now();
    update tenancy.ownership_transfers x set status = 'completed', completed_at = now() where x.id = p_transfer;
    perform audit.record(p_actor, v_x.tenant_id, 'tenancy.ownership_transferred',
                         jsonb_build_object('transfer_id', p_transfer, 'from_user', v_x.from_user,
                                            'to_user', v_x.to_user));
    perform core.events_append('tenant:' || v_x.tenant_id::text, 'tenancy.ownership_transferred',
                               jsonb_build_object('tenant_id', v_x.tenant_id, 'from_user', v_x.from_user,
                                                  'to_user', v_x.to_user));
end $$;
