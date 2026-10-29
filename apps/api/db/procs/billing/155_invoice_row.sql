-- billing.invoice_row: one invoice row as the app and the panel show it.
-- Callers: procedures only (visible_invoice, invoices_list, invoice_extend).
-- Parameters: p (the invoice row).
-- Raises: nothing.
-- Invariants: the one mapping from billing.invoices to billing.invoice_t, so a new column changes only here.
create or replace function billing.invoice_row(p billing.invoices)
returns billing.invoice_t
language sql immutable
set search_path = pg_catalog
as $$
    select (p.id, p.tenant_id, p.period_id, p.boundary_on, p.number, p.status, p.issued_at, p.due_on, p.clock_on,
            p.total_cents, p.credited_cents, p.paid_cents, p.reminded_step, p.version,
            p.last_extended_at)::billing.invoice_t
$$;
