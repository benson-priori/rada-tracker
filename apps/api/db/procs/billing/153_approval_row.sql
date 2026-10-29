-- billing.approval_row: one staff movement as the panel shows it, with the count of approving votes so far.
-- Callers: procedures only (approvals_list; approval_decide and approval_withdraw return it).
-- Parameters: p_approval.
-- Raises: nothing; null when there is no such request.
-- Invariants: read under the caller's context (staff: bypass).
create or replace function billing.approval_row(p_approval uuid)
returns billing.approval_t
language sql stable
set search_path = pg_catalog
as $$
    select (a.id, a.action, a.tenant_id, a.amount_cents, a.subject, a.ref_id, a.payload, a.requested_by,
            a.requested_at, a.needed,
            (select count(*) from billing.approval_votes v where v.approval_id = a.id and v.approve)::integer,
            a.state, a.stale_reason, a.decided_at, a.version)::billing.approval_t
    from billing.approvals a
    where a.id = p_approval
$$;
