-- billing.credit_note_create: correct an invoice by crediting part or all of it, under the approval rule for
-- credit_note.
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_invoice, p_amount_cents (1..the invoice's total less its credits), p_reason (1..200
-- characters of plain text; period_cut is the system's).
-- Raises: RD403 from identity.assert_staff; RD400 reason_invalid, amount_invalid; RD404 invoice_not_found; RD409
-- credit_too_large, and those of billing.movement_open (same_approver, approval_state, approvers_unavailable).
-- Invariants:
--  1. The tenant's account, then the invoice, the subject invoice:<id>; the release then locks receipts.
--  2. Under the seeded rule it applies at once whatever its size, and the detective solo checks count it.
--  3. Applied, the note is written by billing.credit_add and the account settles, so a surplus becomes credit on the
--     tenant's other open invoices or stays as credit. Waiting, nothing moves until billing.credit_note_apply.
--  4. Returns (id, null) when applied, (null, approval_id) while it waits. Audited.
create or replace function billing.credit_note_create(p_actor uuid, p_invoice uuid, p_amount_cents bigint,
                                                      p_reason text)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reason text := btrim(p_reason);
    v_tenant uuid;
    v_inv billing.invoices;
    v_approval uuid;
    v_id uuid;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if v_reason is null or not billing.text_ok(v_reason, 200) or v_reason = 'period_cut' then
        raise exception 'a reason is 1..200 characters of plain text' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    if p_amount_cents is null or p_amount_cents not between 1 and 10000000000 then
        raise exception 'a credit is a positive amount' using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    select i.tenant_id into v_tenant from billing.invoices i where i.id = p_invoice;
    if v_tenant is null then
        raise exception 'no such invoice' using errcode = 'RD404', hint = 'invoice_not_found';
    end if;
    perform 1 from billing.accounts a where a.tenant_id = v_tenant for update;
    select i.* into v_inv from billing.invoices i where i.id = p_invoice for update;
    if p_amount_cents > v_inv.total_cents - v_inv.credited_cents then
        raise exception 'a credit is at most what the invoice has not yet been credited'
            using errcode = 'RD409', hint = 'credit_too_large';
    end if;

    v_approval := billing.movement_open(p_actor, 'credit_note', v_tenant, p_amount_cents, 'invoice:' || p_invoice::text,
                                        p_invoice, jsonb_build_object('invoice_id', p_invoice, 'reason', v_reason));
    if v_approval is null then
        v_id := billing.credit_add(p_invoice, v_tenant, p_amount_cents, v_reason, p_actor);
        perform billing.account_settle(v_tenant);
    end if;
    perform audit.record(p_actor, v_tenant, 'billing.credit_note_created',
                         jsonb_build_object('invoice', p_invoice, 'amount_cents', p_amount_cents, 'reason', v_reason,
                                            'credit_note', v_id, 'approval', v_approval));
    return query select v_id, v_approval;
end $$;
