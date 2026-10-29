-- billing.cut_due: whether the run cuts a tenant's tail period at a mark, for an upgrade (3.6, L2, L3) (internal).
-- Callers: billing.lines_for, billing.job_issue_invoices. One function, so the preview and the run cannot disagree.
-- Parameters: p_tenant, p_mark (a mark inside the tail, the period ending at the account's next start).
-- Returns: true when the newest choice by the mark's 00:00 was promised as an upgrade (kind 'upgrade') at or before
-- the mark and after the tail began, and billing.is_upgrade still holds at the mark; false otherwise.
-- Invariants:
--  1. Reads the kind and applies_on frozen at the choice, so no staff edit after the choice turns a pending
--     downgrade into a cut. The price is checked again at the mark, so terms lowered since the choice make the cut
--     wait for the next start, in the tenant's favour, never as a credit.
--  2. applies_on after the tail's start: a choice the cut already applied never cuts the period it opened, and one
--     held over a mark the tenant was not active at cuts at the next mark.
--  3. Not security definer; reads under the calling procedure's context.
create or replace function billing.cut_due(p_tenant uuid, p_mark date)
returns boolean
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_tail billing.periods;
    v_choice billing.subscriptions;
begin
    select p.* into v_tail
    from billing.accounts a
    join billing.periods p on p.tenant_id = a.tenant_id and p.ends_on = a.next_starts_on
    where a.tenant_id = p_tenant;
    select s.* into v_choice
    from billing.subscriptions s
    where s.tenant_id = p_tenant and s.from_at <= billing.day_start(p_mark)
    order by s.from_at desc
    limit 1;
    return coalesce(v_choice.kind = 'upgrade'
                    and v_choice.applies_on <= p_mark and v_choice.applies_on > v_tail.starts_on
                    and p_mark > v_tail.starts_on and p_mark < v_tail.ends_on
                    and billing.is_upgrade(p_tenant, v_tail, v_choice.package_code, p_mark), false);
end $$;
