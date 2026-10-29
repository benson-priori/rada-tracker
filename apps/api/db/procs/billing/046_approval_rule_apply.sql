-- billing.approval_rule_apply: carry out the end of a rule change.
-- Callers: billing.approval_apply (decide and withdraw, holding the approval row) and billing.approval_rule_set (a
-- change that applies at once).
-- Parameters: p_approval (an approval_rule request); p_approved.
-- Returns: null, or the hint of the re-check that failed: version_conflict (another rule applied since the request),
-- approvers_unavailable (staff changed since, and the new count would freeze the action).
-- Raises: RD404 approval_not_found when the request is not a rule change (a dispatch bug).
-- Invariants:
--  1. Locks the action's approval_actions row after the approval row. A reject, a withdrawal or a failed re-check
--     changes nothing.
--  2. A raise begins now. A lowering begins after the delay of the rule it lowers, whatever the new rule's own delay;
--     because the rule in force is the newest written, a later raise still ends it.
--  3. Moves the action's version, so a request read before it is stale.
--  4. Not security definer; no exception handler.
create or replace function billing.approval_rule_apply(p_approval uuid, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_row billing.approvals;
    v_action billing.approval_actions;
    v_from billing.approval_rules;
    v_needed integer;
    v_above bigint;
    v_delay interval;
begin
    select a.* into v_row from billing.approvals a where a.id = p_approval and a.action = 'approval_rule';
    if v_row.id is null then
        raise exception 'no such rule change' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    if not p_approved then
        return null;
    end if;
    select k.* into v_action from billing.approval_actions k where k.key = substr(v_row.subject, 6) for update;
    if v_action.version is distinct from (v_row.payload ->> 'version')::integer then
        return 'version_conflict';
    end if;
    v_needed := (v_row.payload ->> 'approvals_needed')::integer;
    v_above := (v_row.payload ->> 'above_cents')::bigint;
    v_delay := (v_row.payload ->> 'delay')::interval;
    if v_needed > 0 and billing.approver_count(v_action.permission, null) - 1 < v_needed then
        return 'approvers_unavailable';
    end if;
    v_from := billing.rule_at(v_action.key, now());
    insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by)
    values (v_action.key, v_action.moves_money,
            now() + case when billing.rule_lowers(v_from, v_needed, v_above, v_delay) then v_from.delay
                         else interval '0' end,
            v_needed, v_above, v_delay, v_row.requested_by);
    update billing.approval_actions k set version = k.version + 1 where k.key = v_action.key;
    return null;
end $$;
