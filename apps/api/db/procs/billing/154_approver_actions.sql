-- billing.approver_actions: the approvable actions a staff member may see, and the RLS context for the calling
-- procedure.
-- Callers: procedures only (approvals_list, approval_rules_list).
-- Parameters: p_actor.
-- Raises: RD403 from identity.assert_staff (actor_unknown, actor_disabled, not_staff, permission_denied when the actor
-- holds no action's permission).
-- Invariants: an action is visible to the holders of its own permission (approval_actions.permission), the same staff
-- who request and decide it, so the rule stays data. Sets the bypass context through identity.assert_staff.
create or replace function billing.approver_actions(p_actor uuid)
returns text[]
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_actions text[];
    v_perm text;
begin
    select array_agg(k.key order by k.key), min(k.permission) into v_actions, v_perm
    from billing.approval_actions k
    where identity.staff_has(p_actor, k.permission);
    perform identity.assert_staff(p_actor, coalesce(v_perm, 'customer_billing_edit'));
    return v_actions;
end $$;
