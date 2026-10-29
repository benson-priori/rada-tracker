-- billing.approval_decide: one staff member's vote on a request that waits, and its end once the vote decides it.
-- Callers: rada_api (staff holding the request's action's permission).
-- Parameters: p_actor, p_approval, p_approve, p_reason (1..200 characters of plain text; required to reject),
-- p_version (the request's, as read).
-- Raises: RD403 from billing.approver_actions, permission_denied (the bootstrap actor, or the action's permission
-- not held), staff_untrusted (the decider's account is in its first 72 hours, see identity.staff_trusted),
-- same_approver (the requester); RD400 reason_invalid; RD404 approval_not_found; RD409 approval_state (not
-- waiting, or a second vote by the same person), version_conflict.
-- Invariants:
--  1. Locks only the approval row; the action's _apply (billing.approval_apply) then takes its own locks in the money
--     order, after it.
--  2. One reject ends the request rejected. Approving votes reaching needed end it applied, or stale with the failed
--     re-check's hint when _apply refused under its locks. Fewer leave it waiting, its version unchanged, so another
--     approver's read stays current.
--  3. Returns billing.approval_row. Audited, with the event billing.approval_decided.
create or replace function billing.approval_decide(p_actor uuid, p_approval uuid, p_approve boolean, p_reason text,
                                                   p_version integer)
returns billing.approval_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reason text := btrim(p_reason);
    v_actions text[];
    v_row billing.approvals;
    v_result text;
    v_state text;
begin
    if p_actor = identity.bootstrap_actor() then
        raise exception 'the setup account never decides' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    v_actions := billing.approver_actions(p_actor);
    if (v_reason is null and not p_approve) or (v_reason is not null and not billing.text_ok(v_reason, 200)) then
        raise exception 'a reason is 1..200 characters of plain text, and a reject gives one'
            using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select a.* into v_row from billing.approvals a where a.id = p_approval for update;
    if not found then
        raise exception 'no such request' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    if not v_row.action = any(v_actions) then
        raise exception 'deciding % needs its permission', v_row.action using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if not identity.staff_trusted(p_actor, (select k.permission from billing.approval_actions k
                                            where k.key = v_row.action)) then
        raise exception 'a staff account takes part in a two-person rule 72 hours after it is created or reset'
            using errcode = 'RD403', hint = 'staff_untrusted';
    end if;
    if v_row.requested_by = p_actor then
        raise exception 'a request is decided by someone else' using errcode = 'RD403', hint = 'same_approver';
    end if;
    if v_row.state <> 'pending'
       or exists (select 1 from billing.approval_votes v where v.approval_id = p_approval and v.staff_id = p_actor) then
        raise exception 'that request is not waiting for you' using errcode = 'RD409', hint = 'approval_state';
    end if;
    if p_version is distinct from v_row.version then
        raise exception 'the request changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;

    insert into billing.approval_votes(approval_id, staff_id, approve, reason)
    values (p_approval, p_actor, p_approve, v_reason);

    if not p_approve or (select count(*) from billing.approval_votes v
                         where v.approval_id = p_approval and v.approve) >= v_row.needed then
        v_result := billing.approval_apply(p_approval, v_row.action, p_approve);
        v_state := case when not p_approve then 'rejected' when v_result is null then 'applied' else 'stale' end;
        update billing.approvals a
        set state = v_state,
            stale_reason = case when v_state = 'stale' then v_result end,
            version = a.version + 1
        where a.id = p_approval;
    end if;

    perform audit.record(p_actor, v_row.tenant_id, 'billing.approval_decided',
                         jsonb_build_object('approval', p_approval, 'action', v_row.action, 'subject', v_row.subject,
                                            'approve', p_approve, 'reason', v_reason,
                                            'state', coalesce(v_state, 'pending'),
                                            'stale_reason', case when v_state = 'stale' then v_result end));
    return billing.approval_row(p_approval);
end $$;
