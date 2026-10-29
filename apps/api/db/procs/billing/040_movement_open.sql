-- billing.movement_open: record a staff movement under its action's approval rule, and say whether it applies now
-- (internal, no grant).
-- Callers: each approvable action's own procedure, after its own checks and under its own locks, holding the
-- subject's row: the receipt, the invoice, or the action's approval_actions row.
-- Parameters: p_actor (the requester), p_action, p_tenant (null for a held receipt or a rule), p_amount_cents (null
-- exactly when the action moves no money), p_subject (receipt:<id>, invoice:<id> or rule:<action>), p_ref, p_payload
-- (what apply needs that no typed row holds).
-- Returns: null when the movement applies now, otherwise the id of the request that waits.
-- Raises: RD400 action_unknown, amount_invalid; RD403 permission_denied (no staff context, the bootstrap actor, or an
-- actor without the action's permission), staff_untrusted (the requester's account is in its first 72 hours, see
-- identity.staff_trusted), same_approver; RD409 approval_state, approvers_unavailable.
-- Invariants:
--  1. Every movement writes a row: applied with needed 0 when it applies now, otherwise pending, so the day sum and
--     the solo checks read one table.
--  2. While a request on the subject waits, nothing else moves on it; the caller's subject lock makes the check
--     race-free, and approvals_one_pending backs it.
--  3. The run of requests on the subject since its latest applied one whose action ends a run decides the rest: a
--     rejected requester is refused on every action, and any rejected, withdrawn or stale end makes every request
--     wait for at least one other person.
--  4. The day sum is the requester's movements of this action and tenant (a held receipt is its own bucket) on this
--     Nairobi day, applied or pending, this one included, so splitting gains nothing. An advisory lock on the bucket
--     serialises two movements that share no row lock, such as refunds of two held receipts. The sum is its own
--     statement after the lock, so it sees the other holder's committed row under READ COMMITTED, the platform's
--     isolation. Under REPEATABLE READ the snapshot predates the lock and the sum would miss that row.
--  5. needed is frozen here, never below the action's floor (approval_actions.min_needed), whatever the rule, the day
--     sum or a spoiled run say. A request that waits must be decidable: enough other staff hold the permission and
--     count as people (identity.staff_trusted), the bootstrap actor never counted.
--  6. Not security definer; no exception handler.
--  7. The requester counts as a person too, on every movement, solo or not: an account in its first 72 hours
--     opens none, so one person's second account neither asks for their own approval nor adds a second day sum.
create or replace function billing.movement_open(p_actor uuid, p_action text, p_tenant uuid, p_amount_cents bigint,
                                                 p_subject text, p_ref uuid, p_payload jsonb default '{}')
returns uuid
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_action billing.approval_actions;
    v_rule billing.approval_rules;
    v_since timestamptz;
    v_spoiled boolean;
    v_sum bigint;
    v_needed integer;
    v_id uuid;
begin
    if current_setting('app.bypass_rls', true) is distinct from 'on' or p_actor = identity.bootstrap_actor() then
        raise exception 'a movement is opened by a staff member, in a staff context'
            using errcode = 'RD403', hint = 'permission_denied';
    end if;
    select * into v_action from billing.approval_actions k where k.key = p_action;
    if not found then
        raise exception 'unknown action %', p_action using errcode = 'RD400', hint = 'action_unknown';
    end if;
    if not identity.staff_has(p_actor, v_action.permission) then
        raise exception 'the requester lacks %', v_action.permission using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if not identity.staff_trusted(p_actor, v_action.permission) then
        raise exception 'a staff account takes part in a two-person rule 72 hours after it is created or reset'
            using errcode = 'RD403', hint = 'staff_untrusted';
    end if;
    if (p_amount_cents is null) = v_action.moves_money or p_amount_cents < 0 then
        raise exception 'an action that moves money names its amount, and only then'
            using errcode = 'RD400', hint = 'amount_invalid';
    end if;

    if exists (select 1 from billing.approvals a where a.subject = p_subject and a.state = 'pending') then
        raise exception 'a request is waiting on %', p_subject using errcode = 'RD409', hint = 'approval_state';
    end if;

    select coalesce(max(a.decided_at), '-infinity') into v_since
    from billing.approvals a
    join billing.approval_actions k on k.key = a.action
    where a.subject = p_subject and a.state = 'applied' and k.ends_run;
    if exists (select 1 from billing.approvals a
               where a.subject = p_subject and a.state = 'rejected' and a.decided_at > v_since
                 and a.requested_by = p_actor) then
        raise exception 'a colleague refused your request on %', p_subject
            using errcode = 'RD403', hint = 'same_approver';
    end if;
    v_spoiled := exists (select 1 from billing.approvals a
                         where a.subject = p_subject and a.state in ('rejected', 'withdrawn', 'stale')
                           and a.decided_at > v_since);

    v_rule := billing.rule_at(p_action, now());
    if v_action.moves_money then
        perform pg_advisory_xact_lock(hashtextextended(
            'billing.day_sum:' || p_actor || ':' || p_action || ':' || coalesce(p_tenant::text, '-'), 0));
        select p_amount_cents + coalesce(sum(a.amount_cents), 0) into v_sum
        from billing.approvals a
        where a.requested_by = p_actor and a.action = p_action and a.tenant_id is not distinct from p_tenant
          and a.requested_at >= billing.day_start(billing.day_of(now())) and a.state in ('pending', 'applied');
    end if;
    v_needed := greatest(case
        when v_spoiled then greatest(v_rule.approvals_needed, 1)
        when v_rule.approvals_needed = 0 then 0
        when v_action.moves_money and v_sum <= v_rule.above_cents then 0
        else v_rule.approvals_needed
    end, v_action.min_needed);

    if v_needed > 0 and billing.approver_count(v_action.permission, p_actor) < v_needed then
        raise exception 'fewer than % other staff can decide %', v_needed, p_action
            using errcode = 'RD409', hint = 'approvers_unavailable';
    end if;

    insert into billing.approvals(action, moves_money, tenant_id, amount_cents, subject, ref_id, payload, requested_by,
                                  needed, state)
    values (p_action, v_action.moves_money, p_tenant, p_amount_cents, p_subject, p_ref, coalesce(p_payload, '{}'),
            p_actor, v_needed, case when v_needed = 0 then 'applied' else 'pending' end)
    returning id into v_id;
    return case when v_needed > 0 then v_id end;
end $$;
