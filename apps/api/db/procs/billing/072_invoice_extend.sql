-- billing.invoice_extend: staff move an open invoice's due date later (the user's decision: one person, audited with
-- the reason, and shown by the invoice_extended_7d check).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_invoice, p_due_on (later than the invoice's due date, and at most 366 days after its
-- boundary), p_reason (1..200 characters of plain text), p_version (the invoice's, as read).
-- Returns: the invoice as it now stands.
-- Raises: RD403 from identity.assert_staff; RD400 reason_invalid, day_invalid; RD404 invoice_not_found; RD409
-- invoice_paid, version_conflict.
-- Invariants:
--  1. Later dates only, on an open invoice: a paid one has nothing left to fall due. The cap stops a mistyped year.
--     The invoice's guard refuses an earlier date and stamps last_extended_at, which invoice_extended_7d reads.
--  2. Locks the account, then the invoice, as every money path does, and calls billing.account_settle last, which
--     can lift a pause and moves next_action_at to the new clock. The account's version is untouched.
--  3. Moves the invoice's version, so a second extend from the same read is version_conflict.
--  4. Audited with the old and the new due date and the reason.
create or replace function billing.invoice_extend(p_actor uuid, p_invoice uuid, p_due_on date, p_reason text,
                                                  p_version integer)
returns billing.invoice_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reason text := btrim(p_reason);
    v_tenant uuid;
    v_inv billing.invoices;
    v_was date;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if v_reason is null or not billing.text_ok(v_reason, 200) then
        raise exception 'a reason is 1..200 characters of plain text' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select i.tenant_id into v_tenant from billing.invoices i where i.id = p_invoice;
    if v_tenant is null then
        raise exception 'no such invoice' using errcode = 'RD404', hint = 'invoice_not_found';
    end if;
    perform 1 from billing.accounts a where a.tenant_id = v_tenant for update;
    select i.* into v_inv from billing.invoices i where i.id = p_invoice for update;
    if v_inv.version is distinct from p_version then
        raise exception 'the invoice changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    if v_inv.status <> 'open' then
        raise exception 'a paid invoice has nothing left to fall due' using errcode = 'RD409', hint = 'invoice_paid';
    end if;
    if p_due_on is null or p_due_on <= v_inv.due_on or p_due_on > v_inv.boundary_on + 366 then
        raise exception 'the new due date is later than %, and at most 366 days after %', v_inv.due_on,
            v_inv.boundary_on using errcode = 'RD400', hint = 'day_invalid';
    end if;

    v_was := v_inv.due_on;
    update billing.invoices i set due_on = p_due_on, version = i.version + 1 where i.id = p_invoice
    returning i.* into v_inv;
    perform audit.record(p_actor, v_tenant, 'billing.invoice_extended', jsonb_build_object(
        'invoice', p_invoice, 'from', v_was, 'to', p_due_on, 'reason', v_reason));
    perform billing.account_settle(v_tenant);
    return billing.invoice_row(v_inv);
end $$;
