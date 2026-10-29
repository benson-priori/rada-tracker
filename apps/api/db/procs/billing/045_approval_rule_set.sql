-- billing.approval_rule_set: ask to change an action's approval rule; it is itself the approvable action approval_rule.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_action (the action whose rule changes), p_approvals_needed (the action's floor, its
-- approval_actions.min_needed, up to 3 other people: never below the floor, so the stored rule never shows fewer than
-- apply), p_above_cents (the day bound, 0 for an action that moves no money), p_delay (0..7 days: how long a later
-- lowering of the new rule waits), p_reason (1..200 characters of plain text), p_version (the action's, as
-- approval_rules_list showed it).
-- Raises: RD403 from identity.assert_staff; RD400 reason_invalid, action_unknown, rule_invalid; RD409
-- version_conflict, approval_state (a lowering while another waits to take effect), approvers_unavailable (the new
-- count leaves a requester of the action without enough deciders), and those of billing.movement_open.
-- Invariants:
--  1. Holds the action's approval_actions row, the subject rule:<action>, so one change per action is open at a time.
--  2. The rule in force for approval_rule governs the request, so nobody lowers a control alone.
--  3. Applied at once (the rule for approval_rule needs nobody), it is written as approval_rule_apply writes it. Two
--     raises of one action in one transaction share from_at and fail on the primary key; no caller makes two.
--  4. Returns (id, null) when applied at once, id being the movement's approvals row; (null, approval_id) while it
--     waits. Audited: billing.approval_rule_lowered for a lowering, so every platform_settings holder sees it at
--     request, otherwise billing.approval_rule_set.
create or replace function billing.approval_rule_set(p_actor uuid, p_action text, p_approvals_needed integer,
                                                     p_above_cents bigint, p_delay interval, p_reason text,
                                                     p_version integer)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reason text := btrim(p_reason);
    v_action billing.approval_actions;
    v_lowering boolean;
    v_approval uuid;
    v_id uuid;
    v_result text;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if v_reason is null or not billing.text_ok(v_reason, 200) then
        raise exception 'a reason is 1..200 characters of plain text' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select k.* into v_action from billing.approval_actions k where k.key = p_action for update;
    if not found then
        raise exception 'unknown action %', p_action using errcode = 'RD400', hint = 'action_unknown';
    end if;
    if p_version is distinct from v_action.version then
        raise exception 'the rule changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    if p_approvals_needed is null or p_approvals_needed not between v_action.min_needed and 3
       or p_above_cents is null or p_above_cents not between 0 and 10000000000
       or (not v_action.moves_money and p_above_cents <> 0)
       or p_delay is null or p_delay not between interval '0' and interval '7 days' then
        raise exception 'a rule is floor..3 approvers, a bound only on an action that moves money, and 0..7 days'
            using errcode = 'RD400', hint = 'rule_invalid';
    end if;
    if p_approvals_needed > 0 and billing.approver_count(v_action.permission, null) - 1 < p_approvals_needed then
        raise exception 'fewer than % people besides a requester can decide %', p_approvals_needed, p_action
            using errcode = 'RD409', hint = 'approvers_unavailable';
    end if;
    v_lowering := billing.rule_lowers(billing.rule_at(p_action, now()), p_approvals_needed, p_above_cents, p_delay);
    if v_lowering and billing.rule_waiting(p_action, now()) is not null then
        raise exception 'a lowering of % already waits to take effect', p_action
            using errcode = 'RD409', hint = 'approval_state';
    end if;

    v_approval := billing.movement_open(p_actor, 'approval_rule', null, null, 'rule:' || p_action, null,
                                        jsonb_build_object('version', v_action.version,
                                                           'approvals_needed', p_approvals_needed,
                                                           'above_cents', p_above_cents, 'delay', p_delay,
                                                           'reason', v_reason));
    if v_approval is null then
        select a.id into v_id
        from billing.approvals a
        where a.subject = 'rule:' || p_action and a.state = 'applied' and a.requested_by = p_actor
        order by a.decided_at desc
        limit 1;
        v_result := billing.approval_rule_apply(v_id, true);
        if v_result is not null then
            raise exception 'the rule cannot change now' using errcode = 'RD409', hint = v_result;
        end if;
    end if;

    perform audit.record(p_actor, null,
                         case when v_lowering then 'billing.approval_rule_lowered' else 'billing.approval_rule_set' end,
                         jsonb_build_object('action', p_action, 'approvals_needed', p_approvals_needed,
                                            'above_cents', p_above_cents, 'delay', p_delay, 'reason', v_reason,
                                            'approval', v_approval));
    return query select v_id, v_approval;
end $$;
