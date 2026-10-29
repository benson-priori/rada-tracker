-- billing.rule_waiting: the lowering of an action's rule that waits to take effect after an instant (internal).
-- Callers: billing.approval_rule_set, billing.approval_rules_list.
-- Parameters: p_action, p_at.
-- Returns: a row not yet begun at p_at, written no earlier than the rule in force then (billing.rule_at), so it takes
-- over at its from_at by the same order; null when none waits. A raise written after it ends it. Only a lowering
-- starts later than it is written, so at most one waits.
-- Invariants: not security definer. Read-only.
create or replace function billing.rule_waiting(p_action text, p_at timestamptz)
returns billing.approval_rules
language sql stable
set search_path = pg_catalog
as $$
    select n.*
    from billing.approval_rules n
    where n.action = p_action and n.from_at > p_at
      and n.set_at >= (select r.set_at from billing.rule_at(p_action, p_at) r)
    order by n.set_at desc, n.from_at desc
    limit 1
$$;
