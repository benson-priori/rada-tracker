-- billing.change_applies_on: what a package choice made at an instant promises, frozen on its row (3.6, L2, L3)
-- (internal).
-- Callers: billing.subscription_change.
-- Parameters: p_tenant, p_package (the package chosen), p_at (the choice's instant).
-- Returns: one row, or none when the tenant has no account:
--  1. no billable period holds p_at (a trial, a skip, or before the first period): ('other', p_at's day), because the
--     features follow the choice at once and the first period bills it (Q14);
--  2. a next mark is set and billing.is_upgrade holds for the tail on it: ('upgrade', next_mark_on);
--  3. otherwise: ('other', next_starts_on).
-- Raises: RD409 boundary_pending (the account's next boundary is on or before p_at's day: the run has yet to decide
-- it; or the run has already decided one after p_at's day, a period or a block starting later, so p_at is older than
-- the account row, as when a choice begun just before midnight waited on the account lock: the retry reads a fresh
-- now()).
-- Invariants:
--  1. Never promises from an undecided boundary, nor from before a decided one, so the account row is exactly
--     current for p_at and its next mark and next start are the first boundaries the run decides after the choice.
--  2. billing.is_upgrade is the test billing.cut_due repeats at the mark, so the run keeps the promise, unless terms
--     are lowered in between: then the cut waits for the next start, in the tenant's favour.
--  3. Not security definer; reads under the calling procedure's context.
create or replace function billing.change_applies_on(p_tenant uuid, p_package text, p_at timestamptz)
returns table(kind text, applies_on date)
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_acc billing.accounts;
    v_tail billing.periods;
begin
    select a.* into v_acc from billing.accounts a where a.tenant_id = p_tenant;
    if not found then
        return;
    end if;
    if coalesce(v_acc.next_mark_on, v_acc.next_starts_on) <= billing.day_of(p_at)
       or v_acc.block_from > billing.day_of(p_at)
       or exists (select 1 from billing.periods p
                  where p.tenant_id = p_tenant and p.starts_on > billing.day_of(p_at)) then
        raise exception 'billing is issuing this account''s invoice; try again in a few minutes'
            using errcode = 'RD409', hint = 'boundary_pending';
    end if;
    if not exists (select 1 from billing.period_at(p_tenant, p_at) x where x.kind = 'billable') then
        return query select 'other'::text, billing.day_of(p_at);
        return;
    end if;
    select p.* into v_tail from billing.periods p where p.tenant_id = p_tenant and p.ends_on = v_acc.next_starts_on;
    if v_acc.next_mark_on is not null and billing.is_upgrade(p_tenant, v_tail, p_package, v_acc.next_mark_on) then
        return query select 'upgrade'::text, v_acc.next_mark_on;
    else
        return query select 'other'::text, v_acc.next_starts_on;
    end if;
end $$;
