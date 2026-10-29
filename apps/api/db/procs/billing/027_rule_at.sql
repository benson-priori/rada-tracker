-- billing.rule_at: the approval rule in force for an action at an instant (internal).
-- Callers: billing.movement_open, billing.approval_rule_set, billing.approval_rules_list.
-- Parameters: p_action, p_at.
-- Returns: among the action's rows begun by p_at, the one written last, ties (rows written in one transaction) to the
-- later start; null for an unknown action. So a lowering scheduled for later never undoes a raise written after it.
-- Invariants: not security definer. The seed gives every action a row from the origin.
create or replace function billing.rule_at(p_action text, p_at timestamptz)
returns billing.approval_rules
language sql stable
set search_path = pg_catalog
as $$
    select r.*
    from billing.approval_rules r
    where r.action = p_action and r.from_at <= p_at
    order by r.set_at desc, r.from_at desc
    limit 1
$$;
