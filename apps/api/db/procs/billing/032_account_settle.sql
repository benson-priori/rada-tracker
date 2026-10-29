-- billing.account_settle: apply a tenant's free money to its open invoices, then lift or keep its pause and set when
-- the reminders job next has something to do for it (internal).
-- Callers: every path that moves a tenant's money, due dates, reminders or pause: billing.job_issue_invoices,
-- billing.job_apply_receipts, billing.job_invoice_reminders, the money-in procedures and their _apply,
-- billing.credit_note_apply, billing.invoice_extend.
-- Parameters: p_tenant. A tenant with no account has nothing to settle.
-- Invariants: not security definer; no exception handler, so it opens no subtransaction. It takes the account row for
-- update (free when the caller holds it), then the open invoices in period order, then the receipts with free money
-- in id order. Each active receipt's free amount (a pending refund stays reserved) goes to the open invoices, oldest
-- boundary first, from the oldest payment first. The pause lifts, audited, the moment no open invoice is past its
-- pause instant; while one is, restricted_for names it, the paused invoice first. next_action_at is the earlier of the
-- reminded invoice's next step and, while not paused, the earliest open invoice's pause becoming due; null when
-- nothing is open. The account's version is untouched, so a payment never makes a staff edit stale.
create or replace function billing.account_settle(p_tenant uuid)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_acc record;
    v_pay record;
    v_since timestamptz;
    v_for uuid;
    v_next timestamptz;
begin
    select a.restricted_since, a.restricted_for into v_acc
    from billing.accounts a where a.tenant_id = p_tenant for update;
    if not found then
        return;
    end if;
    perform 1 from billing.invoices i
    where i.tenant_id = p_tenant and i.status = 'open'
    order by i.boundary_on for update;
    perform 1 from billing.receipts r
    where r.tenant_id = p_tenant and r.state = 'active' and r.allocated_cents + r.refunded_cents < r.amount_cents
    order by r.id for update;

    for v_pay in
        with free as (
            select r.id, r.amount_cents - r.allocated_cents - r.refunded_cents as amount,
                   (sum(r.amount_cents - r.allocated_cents - r.refunded_cents) over w)::bigint as upto
            from billing.receipts r
            where r.tenant_id = p_tenant and r.state = 'active'
              and r.allocated_cents + r.refunded_cents < r.amount_cents
            window w as (order by r.paid_at, r.id)
        ), owed as (
            select i.id, i.total_cents - i.credited_cents - i.paid_cents as amount,
                   (sum(i.total_cents - i.credited_cents - i.paid_cents) over w)::bigint as upto
            from billing.invoices i
            where i.tenant_id = p_tenant and i.status = 'open'
            window w as (order by i.boundary_on)
        )
        select f.id as receipt_id, o.id as invoice_id,
               least(f.upto, o.upto) - greatest(f.upto - f.amount, o.upto - o.amount) as amount
        from free f
        join owed o on f.upto - f.amount < o.upto and o.upto - o.amount < f.upto
        order by o.upto, f.upto
    loop
        perform billing.allocation_add(v_pay.receipt_id, v_pay.invoice_id, p_tenant, v_pay.amount, 'settle');
    end loop;

    if v_acc.restricted_for is not null then
        select i.id into v_for
        from billing.invoices i
        where i.tenant_id = p_tenant and i.status = 'open' and billing.pause_at(i.clock_on) <= now()
        order by i.id = v_acc.restricted_for desc, i.boundary_on
        limit 1;
        if v_for is null then
            perform audit.record(null, p_tenant, 'billing.pause_lifted',
                                 jsonb_build_object('invoice', v_acc.restricted_for));
        else
            v_since := v_acc.restricted_since;
        end if;
    end if;

    select least((select billing.step_at(r.due_on, r.clock_on, min(d.step))
                  from unnest(s.reminder_days) d(step)
                  where d.step > r.reminded_step),
                 case when v_for is null then
                     (select min(billing.pause_at(i.clock_on)) + interval '30 minutes'
                      from billing.invoices i
                      where i.tenant_id = p_tenant and i.status = 'open')
                 end)
    into v_next
    from (select i.due_on, i.clock_on, i.reminded_step
          from billing.invoices i
          where i.tenant_id = p_tenant and i.status = 'open'
          order by i.due_on, i.boundary_on
          limit 1) r
    cross join billing.settings s;

    update billing.accounts a
    set restricted_since = v_since, restricted_for = v_for, next_action_at = v_next
    where a.tenant_id = p_tenant
      and (a.restricted_since, a.restricted_for, a.next_action_at) is distinct from (v_since, v_for, v_next);
end $$;
