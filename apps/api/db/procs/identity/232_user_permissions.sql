-- identity.user_permissions: every permission a user holds, unioned over all the roles the user holds.
-- Callers: rada_api.
-- Parameters: p_user_id.
-- Raises: nothing.
-- Invariants: read-only; zero rows for an unknown user. Staff and technician roles read the matrix by (kind, role);
-- an owner_user holds no role of its own, its matrix role is the role of each active membership, so the owner part
-- is the union over those memberships (tenant scoping stays with tenancy.assert_member). The membership read lifts
-- tenant RLS for this call only and restores the caller's setting.
create or replace function identity.user_permissions(p_user_id uuid)
returns setof text
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_prev text := coalesce(current_setting('app.bypass_rls', true), 'off');
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select pm.perm from identity.user_roles ur
        join identity.permission_matrix pm on pm.kind = ur.kind and pm.role is not distinct from ur.role
        where ur.user_id = p_user_id
        union
        select pm.perm from identity.user_roles ur
        join tenancy.memberships m on m.user_id = ur.user_id and m.status = 'active'
        join identity.permission_matrix pm on pm.kind = 'owner_user' and pm.role = m.role
        where ur.user_id = p_user_id and ur.kind = 'owner_user';
    perform set_config('app.bypass_rls', v_prev, true);
end $$;
