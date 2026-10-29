-- billing.invoice_lines: an invoice's lines, one per vehicle per period billed, by plate.
-- Callers: rada_api (members with billing_manage; staff with customers_view).
-- Parameters: p_actor, p_tenant, p_invoice.
-- Raises: RD403 from billing.assert_billing_reader; RD404 invoice_not_found, also for another tenant's invoice.
-- Invariants: read-only, on invoice_lines_by_invoice. The plate is the one at issue.
create or replace function billing.invoice_lines(p_actor uuid, p_tenant uuid, p_invoice uuid)
returns setof billing.invoice_line_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    perform billing.visible_invoice(p_actor, p_tenant, p_invoice);
    return query
    select l.invoice_id, l.vehicle_id, l.plate, l.period_id, l.kind, l.package_code, l.from_on, l.to_on, l.amount_cents
    from billing.invoice_lines l
    where l.invoice_id = p_invoice and l.tenant_id = p_tenant
    order by l.plate, l.from_on, l.vehicle_id;
end $$;
