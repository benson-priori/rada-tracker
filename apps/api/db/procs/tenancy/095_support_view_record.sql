-- tenancy.support_view_record: one audit row per request a staff actor makes under a support grant, so the owner
-- sees exactly what support looked at.
-- Callers: rada_api.
-- Parameters: p_grant, p_staff (fleet_view_granted), p_what (route or description, up to 200 chars).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 grant_not_found.
-- Invariants: the grant must still be active; the audit row carries the tenant so it appears in the owner's
-- activity list.
create or replace function tenancy.support_view_record(p_grant uuid, p_staff uuid, p_what text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_tenant uuid;
begin
    perform identity.assert_staff(p_staff, 'fleet_view_granted');
    select g.tenant_id into v_tenant from tenancy.support_grants g
    where g.id = p_grant and g.ended_at is null and g.until > now();
    if v_tenant is null then
        raise exception 'no active grant' using errcode = 'RD404', hint = 'grant_not_found';
    end if;
    perform audit.record(p_staff, v_tenant, 'tenancy.support_view',
                         jsonb_build_object('grant_id', p_grant, 'what', left(p_what, 200)));
end $$;
