-- billing.visible_invoice: one invoice of a tenant, for an actor who may read that tenant's billing, and the RLS
-- context for the calling procedure.
-- Callers: procedures only (invoice_get, invoice_lines, invoice_allocations, invoice_credit_notes).
-- Parameters: p_actor, p_tenant, p_invoice.
-- Raises: RD403 from billing.assert_billing_reader; RD404 invoice_not_found.
-- Invariants: another tenant's invoice is invoice_not_found, the same answer as a missing one, so an id cannot be
-- probed. A member's context hides it by policy, and staff (bypass) are held to p_tenant by the filter here.
create or replace function billing.visible_invoice(p_actor uuid, p_tenant uuid, p_invoice uuid)
returns billing.invoice_t
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v billing.invoices;
begin
    perform billing.assert_billing_reader(p_actor, p_tenant);
    select * into v from billing.invoices i where i.id = p_invoice and i.tenant_id = p_tenant;
    if not found then
        raise exception 'no such invoice' using errcode = 'RD404', hint = 'invoice_not_found';
    end if;
    return billing.invoice_row(v);
end $$;
