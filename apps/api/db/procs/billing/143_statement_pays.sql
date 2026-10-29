-- billing.statement_pays: whether a statement line's transaction type is money paid into the paybill (internal).
-- Callers: procedures only (billing.job_verify_receipts, billing.job_invariants).
-- Parameters: p_kind (the provider's transaction type, lowercased, as billing.statement_lines keeps it).
-- Raises: nothing; false for null.
-- Invariants: the one list of paying types. Only a paying line verifies a receipt or counts as unmatched; any other
-- line with a receipt's TransID decides nothing, so the receipt waits out its 48 hours. The list is Safaricom's
-- documented type for a paybill payment, to be confirmed by the first sandbox recording.
create or replace function billing.statement_pays(p_kind text)
returns boolean
language sql immutable
set search_path = pg_catalog
as $$
    select coalesce(p_kind = any (array['c2b-pay-bill-debit']), false);
$$;
