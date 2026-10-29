-- billing.account_named: the tenant whose billing account a payer's account text names (section 5.2), or null.
-- Callers: procedures only (billing.receipt_classify for a confirmation or a staff entry; billing.receipt_verify_check
-- for the text on the statement), so a receipt and its statement line resolve by one rule.
-- Parameters: p_text (the account text as typed, raw).
-- Raises: nothing.
-- Invariants: the text, trimmed, is exactly 6 ASCII digits, passes the Damm check digit and is an account number.
-- Nothing is stripped to make a number, and nothing is matched by nearness: a typo fails the check digit, so it
-- never lands on another tenant's account. Reads under the caller's context (bypass).
create or replace function billing.account_named(p_text text)
returns uuid
language sql stable
set search_path = pg_catalog
as $$
    select a.tenant_id
    from billing.accounts a
    where a.account_no = case when btrim(p_text) ~ '^[0-9]{6}$' and billing.damm_ok(btrim(p_text))
                              then btrim(p_text) end
$$;
