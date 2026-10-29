-- billing.credit_add: write a credit note on an invoice and release whatever it leaves overpaid (internal).
-- Callers: billing.credit_note_create (applied at once), billing.credit_note_apply, and the period cut (the system's
-- period_cut note, p_by null).
-- Parameters: p_invoice, p_tenant (the invoice's), p_amount_cents (1..what is not yet credited), p_reason, p_by (the
-- staff member, null only for period_cut).
-- Returns: the credit note's id.
-- Raises: RD409 credit_too_large when the amount is more than the invoice's total less its credits; RD409
-- receipt_state from billing.allocation_add.
-- Invariants:
--  1. The caller holds the tenant's account and the invoice, in that order, and calls billing.account_settle last.
--  2. A surplus (credits plus payments over the total) goes back from the receipts whose allocations on the invoice
--     are newest first, as negative credit_release allocations, after their rows are locked in id order. It is the
--     tenant's credit for settle to place.
--  3. The invoice's credited_cents moves in the same statement as its status, after the release, so no row ever
--     fails a check on the way.
--  4. Not security definer; no exception handler.
create or replace function billing.credit_add(p_invoice uuid, p_tenant uuid, p_amount_cents bigint, p_reason text,
                                              p_by uuid)
returns uuid
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_inv billing.invoices;
    v_surplus bigint;
    v_take record;
    v_id uuid;
begin
    select i.* into v_inv from billing.invoices i where i.id = p_invoice and i.tenant_id = p_tenant;
    if v_inv.id is null or p_amount_cents is null
       or p_amount_cents not between 1 and v_inv.total_cents - v_inv.credited_cents then
        raise exception 'a credit is at most what the invoice has not yet been credited'
            using errcode = 'RD409', hint = 'credit_too_large';
    end if;
    v_surplus := v_inv.credited_cents + p_amount_cents + v_inv.paid_cents - v_inv.total_cents;
    if v_surplus > 0 then
        perform 1
        from billing.receipts r
        where r.id in (select a.receipt_id from billing.allocations a where a.invoice_id = p_invoice)
        order by r.id
        for update;
        for v_take in
            with nets as (
                select a.receipt_id, sum(a.amount_cents)::bigint as net, max(a.id) as last
                from billing.allocations a
                where a.invoice_id = p_invoice
                group by a.receipt_id
                having sum(a.amount_cents) > 0
            ), w as (
                select n.receipt_id, n.net, (sum(n.net) over (order by n.last desc))::bigint as upto
                from nets n
            )
            select w.receipt_id, least(w.net, v_surplus - (w.upto - w.net)) as amount
            from w
            where w.upto - w.net < v_surplus
            order by w.upto
        loop
            perform billing.allocation_add(v_take.receipt_id, p_invoice, p_tenant, -v_take.amount, 'credit_release');
        end loop;
    end if;
    update billing.invoices i
    set credited_cents = i.credited_cents + p_amount_cents,
        status = case when i.credited_cents + p_amount_cents + i.paid_cents = i.total_cents then 'paid' else 'open' end
    where i.id = p_invoice;
    insert into billing.credit_notes(invoice_id, tenant_id, amount_cents, reason, created_by)
    values (p_invoice, p_tenant, p_amount_cents, p_reason, p_by)
    returning id into v_id;
    return v_id;
end $$;
