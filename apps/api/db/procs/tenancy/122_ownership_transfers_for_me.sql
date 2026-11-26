-- tenancy.ownership_transfers_for_me: the open, unexpired transfers addressed to the actor, newest first. The
-- incoming owner reads this before they are a member of the tenant.
-- Callers: rada_api.
-- Parameters: p_actor (the target user).
-- Raises: RD403 actor_unknown, actor_disabled.
-- Invariants: read-only; runs under bypass because the target need not be a member of the tenant yet.
create or replace function tenancy.ownership_transfers_for_me(p_actor uuid)
returns setof tenancy.transfer_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
begin
    perform identity.actor_kind(p_actor);
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    return query
        select (tenancy.transfer_row(x.id)).* from tenancy.ownership_transfers x
        where x.to_user = p_actor and x.status in ('started', 'accepted', 'confirmed') and x.expires_at > now()
        order by x.started_at desc;
end $$;
