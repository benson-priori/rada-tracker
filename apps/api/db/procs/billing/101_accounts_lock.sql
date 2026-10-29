-- billing.accounts_lock: take the billing accounts of the given tenants for update, in tenant_id order.
-- Callers: procedures only (every money-in path, before it reads or changes a receipt).
-- Parameters: p_tenants (nulls and repeats are ignored: a held receipt has no tenant).
-- Raises: RD404 account_not_found when a tenant named has no account.
-- Invariants: section 5.3's order. Accounts come first, in tenant_id order, so two paths that need the same two
-- accounts never wait on each other crosswise. Every path to a tenant's invoices and receipts holds its account
-- first, so per tenant they serialise. No exception handler.
create or replace function billing.accounts_lock(p_tenants uuid[])
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_want integer;
    v_got integer;
begin
    select count(distinct t) into v_want from unnest(p_tenants) t where t is not null;
    if v_want = 0 then
        return;
    end if;
    with locked as (
        select a.tenant_id from billing.accounts a
        where a.tenant_id = any(p_tenants)
        order by a.tenant_id
        for update
    )
    select count(*) into v_got from locked;
    if v_got <> v_want then
        raise exception 'that tenant has no billing account' using errcode = 'RD404', hint = 'account_not_found';
    end if;
end $$;
