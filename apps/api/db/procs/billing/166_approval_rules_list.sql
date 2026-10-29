-- billing.approval_rules_list: each approvable action with its rule in force now and the one lowering waiting to take
-- effect, if any.
-- Callers: rada_api (staff holding an action's permission).
-- Parameters: p_actor.
-- Raises: RD403 from billing.approver_actions.
-- Invariants: read-only, one row per action the actor may see (billing.approver_actions); the holders of the
-- approval_rule action's permission see every action, because they set every rule. The rule in force is
-- billing.rule_at (SEC-25); the waiting lowering is billing.rule_waiting (5.7: at most one). version is the action's,
-- for approval_rule_set (D2).
create or replace function billing.approval_rules_list(p_actor uuid)
returns setof billing.approval_rule_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_actions text[];
begin
    v_actions := billing.approver_actions(p_actor);
    return query
    select k.key, k.label, k.moves_money, k.permission, r.approvals_needed, r.above_cents, r.delay, r.from_at,
           r.set_by, n.approvals_needed, n.above_cents, n.delay, n.from_at, k.version
    from billing.approval_actions k
    cross join lateral billing.rule_at(k.key, now()) r
    left join lateral billing.rule_waiting(k.key, now()) n on true
    where k.key = any(v_actions) or 'approval_rule' = any(v_actions)
    order by k.key;
end $$;
