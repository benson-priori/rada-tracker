-- billing.lines_for: the lines a tenant's next boundary would bill, computed from history (internal).
-- Callers: billing.job_issue_invoices, billing.preview_next, the tests. One function, so a change to who is billed
-- changes only here.
-- Parameters: p_tenant, p_boundary (the account's next boundary: its next mark, otherwise its next start).
-- Returns: no lines unless p_boundary is that boundary and the tenant is active at it. At a period start: an advance
-- line for each vehicle linked at its 00:00, at the new period's terms, and, when the tail period is billable, an
-- arrears line for each vehicle that joined inside the tail's last block and is not new, from the block's start. At a
-- mark: nothing when billing.cut_due holds (the run cuts the tail instead), otherwise an
-- addition for each vehicle that joined inside the block and is not new, from the block's start, then for each
-- vehicle linked at the mark, from the mark. A part-period line is round(unit * days left / period_days), half up,
-- at the tail's frozen price. Only positive amounts are returned, and never for a vehicle already billed for the
-- period.
-- Invariants: not security definer; reads under the calling procedure's context. Reads only what is fixed by the
-- boundary's 00:00 (links cannot be backdated; terms, prices and choices start no earlier than written), so a late
-- run returns the same lines.
create or replace function billing.lines_for(p_tenant uuid, p_boundary date)
returns setof billing.preview_line_t
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_at constant timestamptz := billing.day_start(p_boundary);
    v_next_starts_on date;
    v_next_mark_on date;
    v_block_from date;
    v_tail record;
    v_terms record;
begin
    select a.next_starts_on, a.next_mark_on, a.block_from into v_next_starts_on, v_next_mark_on, v_block_from
    from billing.accounts a where a.tenant_id = p_tenant;
    if not found or p_boundary is distinct from coalesce(v_next_mark_on, v_next_starts_on)
       or tenancy.status_at(p_tenant, v_at) is distinct from 'active' then
        return;
    end if;
    select p.id, p.kind, p.package_code, p.unit_price_cents, p.period_days, p.ends_on into v_tail
    from billing.periods p where p.tenant_id = p_tenant and p.ends_on = v_next_starts_on;

    if v_next_mark_on is not null then
        if billing.cut_due(p_tenant, p_boundary) then
            return;
        end if;
        return query
        with joined as (
            select j.vehicle_id, v_block_from as from_on from billing.block_joiners(p_tenant, v_block_from, p_boundary) j
        ), linked as (
            select distinct d.vehicle_id, p_boundary as from_on
            from fleet.vehicle_devices d
            where d.tenant_id = p_tenant and d.effective_from <= v_at and (d.effective_to is null or d.effective_to > v_at)
              and not exists (select 1 from joined j where j.vehicle_id = d.vehicle_id)
        ), owed as (
            select x.vehicle_id, x.from_on,
                   round(v_tail.unit_price_cents::numeric * (v_tail.ends_on - x.from_on) / v_tail.period_days)::bigint
                       as amount_cents
            from (select * from joined union all select * from linked) x
            where not exists (select 1 from billing.invoice_lines l
                              where l.period_id = v_tail.id and l.vehicle_id = x.vehicle_id)
        )
        select p_tenant, p_boundary, o.vehicle_id, v.plate, 'addition'::text, v_tail.package_code, o.from_on,
               v_tail.ends_on, o.amount_cents
        from owed o join fleet.vehicles v on v.id = o.vehicle_id
        where o.amount_cents > 0
        order by o.from_on, v.plate;
        return;
    end if;

    select * into v_terms from billing.period_terms(p_tenant, p_boundary);
    return query
    select p_tenant, p_boundary, d.vehicle_id, v.plate, 'advance'::text, v_terms.package_code, p_boundary,
           p_boundary + v_terms.period_days, v_terms.unit_price_cents::bigint
    from (select distinct d.vehicle_id
          from fleet.vehicle_devices d
          where d.tenant_id = p_tenant and d.effective_from <= v_at
            and (d.effective_to is null or d.effective_to > v_at)) d
    join fleet.vehicles v on v.id = d.vehicle_id
    where v_terms.unit_price_cents > 0
    order by v.plate;

    if v_tail.kind = 'billable' then
        return query
        select p_tenant, p_boundary, x.vehicle_id, v.plate, 'arrears'::text, v_tail.package_code, v_block_from,
               v_tail.ends_on, x.amount_cents
        from (select j.vehicle_id,
                     round(v_tail.unit_price_cents::numeric * (v_tail.ends_on - v_block_from) / v_tail.period_days)::bigint
                         as amount_cents
              from billing.block_joiners(p_tenant, v_block_from, p_boundary) j
              where not exists (select 1 from billing.invoice_lines l
                                where l.period_id = v_tail.id and l.vehicle_id = j.vehicle_id)) x
        join fleet.vehicles v on v.id = x.vehicle_id
        where x.amount_cents > 0
        order by v.plate;
    end if;
end $$;
