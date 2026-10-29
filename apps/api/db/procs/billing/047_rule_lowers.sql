-- billing.rule_lowers: whether a new rule lowers the one it replaces (internal).
-- Callers: billing.approval_rule_set, billing.approval_rule_apply.
-- Parameters: p_from (the rule in force), p_approvals_needed, p_above_cents, p_delay (the new rule).
-- Returns: true when any one control is weaker: fewer approvers, a higher day bound or a shorter delay. So a mixed
-- change is a lowering, and waits.
-- Invariants: pure.
create or replace function billing.rule_lowers(p_from billing.approval_rules, p_approvals_needed integer,
                                               p_above_cents bigint, p_delay interval)
returns boolean
language sql immutable
set search_path = pg_catalog
as $$
    select p_approvals_needed < p_from.approvals_needed or p_above_cents > p_from.above_cents
        or p_delay < p_from.delay
$$;
