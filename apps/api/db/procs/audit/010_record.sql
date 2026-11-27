-- audit.record: append an audit row. Called inside every actor-driven mutating procedure, same transaction.
-- Callers: procedures only (no process role). Rows can never be updated or deleted (trigger on audit.log).
-- Parameters: p_actor (null for machine paths), p_tenant (null for staff or global actions), p_what (dotted
-- event name, for example devices.command_enqueued), p_meta (jsonb details).
-- Raises: nothing of its own.
-- Invariants: the audit row commits with the change it describes or not at all. While app.actor_role is
-- super_admin, set by tenancy.assert_member when a staff super acts inside a tenant without a membership, every row
-- carries meta.by = super_admin, so the tenant's own activity list shows which actions were taken under that power.
create or replace function audit.record(p_actor uuid, p_tenant uuid, p_what text, p_meta jsonb default '{}'::jsonb)
returns bigint
language sql volatile
security definer set search_path = pg_catalog, audit
as $$
    insert into audit.log(actor, tenant, what, meta)
    values (p_actor, p_tenant, p_what,
            coalesce(p_meta, '{}'::jsonb)
            || case when nullif(current_setting('app.actor_role', true), '') = 'super_admin'
                    then jsonb_build_object('by', 'super_admin') else '{}'::jsonb end)
    returning id
$$;

-- audit.list_for_tenant: newest audit rows of a tenant, for one of its members.
-- Callers: rada_api.
-- Parameters: p_actor (member holding audit_view), p_tenant, p_limit (clamped to 1..1000).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: membership is verified here; the tenant id is never trusted from the caller.
drop function if exists audit.list_for_tenant(uuid, integer);
create or replace function audit.list_for_tenant(p_actor uuid, p_tenant uuid, p_limit integer default 100)
returns table(id bigint, at timestamptz, actor uuid, what text, meta jsonb)
language plpgsql volatile
security definer set search_path = pg_catalog, audit
as $$
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'audit_view');
    return query
        select l.id, l.at, l.actor, l.what, l.meta
        from audit.log l
        where l.tenant = p_tenant
        order by l.id desc
        limit greatest(1, least(coalesce(p_limit, 100), 1000));
end $$;
