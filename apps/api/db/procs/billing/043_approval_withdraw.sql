-- billing.approval_withdraw: the requester takes back a request that waits.
-- Callers: rada_api (staff; the requester only).
-- Parameters: p_actor, p_approval, p_reason (1..200 characters of plain text), p_version (the request's, as read).
-- Raises: RD403 from billing.approver_actions, not_requester; RD400 reason_invalid; RD404 approval_not_found; RD409
-- approval_state (not waiting), version_conflict.
-- Invariants: locks only the approval row, then undoes the request through billing.approval_apply as a reject does,
-- and ends it withdrawn whatever that returns. A withdrawal spoils the subject's run exactly as a reject does
-- (billing.movement_open), so it never hands the money a fresh day sum. Returns billing.approval_row. Audited, with the
-- event billing.approval_decided.
create or replace function billing.approval_withdraw(p_actor uuid, p_approval uuid, p_reason text, p_version integer)
returns billing.approval_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reason text := btrim(p_reason);
    v_row billing.approvals;
begin
    perform billing.approver_actions(p_actor);
    if v_reason is null or not billing.text_ok(v_reason, 200) then
        raise exception 'a reason is 1..200 characters of plain text' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select a.* into v_row from billing.approvals a where a.id = p_approval for update;
    if not found then
        raise exception 'no such request' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    if v_row.requested_by <> p_actor then
        raise exception 'only its requester withdraws a request' using errcode = 'RD403', hint = 'not_requester';
    end if;
    if v_row.state <> 'pending' then
        raise exception 'that request is not waiting' using errcode = 'RD409', hint = 'approval_state';
    end if;
    if p_version is distinct from v_row.version then
        raise exception 'the request changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;

    perform billing.approval_apply(p_approval, v_row.action, false);
    update billing.approvals a set state = 'withdrawn', version = a.version + 1 where a.id = p_approval;

    perform audit.record(p_actor, v_row.tenant_id, 'billing.approval_decided',
                         jsonb_build_object('approval', p_approval, 'action', v_row.action, 'subject', v_row.subject,
                                            'reason', v_reason, 'state', 'withdrawn'));
    return billing.approval_row(p_approval);
end $$;
