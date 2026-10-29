-- billing.receipt_lock: take a receipt for a change, after its account and any other account the change needs.
-- Callers: procedures only (the staff money-in commands, their _apply procedures and the receipt job).
-- Parameters: p_receipt; p_also (another tenant the change touches: the new tenant of an assignment or a
-- reassignment, or null); p_version (the version the caller read, or null to check none).
-- Raises: RD404 receipt_not_found, account_not_found (billing.accounts_lock); RD409 version_conflict when the receipt
-- is not at p_version, or changed tenant between the read here and the lock (a reassignment in between: read again).
-- Invariants: section 5.3's order, the accounts in tenant_id order and then the receipt. The receipt's tenant is read
-- first without a lock to know which account to take, and checked again under the lock, so a change never runs
-- holding the wrong account. No exception handler.
create or replace function billing.receipt_lock(p_receipt uuid, p_also uuid, p_version integer)
returns billing.receipts
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_tenant uuid;
    v_row billing.receipts;
begin
    select r.tenant_id into v_tenant from billing.receipts r where r.id = p_receipt;
    if not found then
        raise exception 'no such receipt' using errcode = 'RD404', hint = 'receipt_not_found';
    end if;
    perform billing.accounts_lock(array[v_tenant, p_also]);
    select * into v_row from billing.receipts r where r.id = p_receipt for update;
    if v_row.tenant_id is distinct from v_tenant or (p_version is not null and v_row.version <> p_version) then
        raise exception 'the receipt changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    return v_row;
end $$;
