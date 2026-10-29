-- billing.account_text: a payer's account text in the form both Daraja APIs are read into (internal).
-- Callers: procedures only (billing.job_verify_receipts, comparing a statement line with its receipt).
-- Parameters: p_text (a confirmation's, a statement line's or a staff entry's account text); null reads as empty.
-- Raises: nothing.
-- Invariants: the adapter's normalise_account_ref: runs of white space become one space, the ends are trimmed, and
-- letters are upper case. Text the adapter wrote comes back unchanged, so a staff-typed entry compares as a
-- confirmation does.
create or replace function billing.account_text(p_text text)
returns text
language sql immutable
set search_path = pg_catalog
as $$
    select upper(btrim(regexp_replace(coalesce(p_text, ''), '\s+', ' ', 'g')));
$$;
