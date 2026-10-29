-- billing.receipt_assign_to: give a held receipt to a tenant.
-- Callers: procedures only (billing.receipt_assign when nobody else need approve, billing.receipt_assign_apply).
-- Parameters: p_receipt (held, checked by billing.receipt_refusal); p_tenant.
-- Raises: nothing of its own.
-- Invariants: the caller holds the tenant's account, then the receipt. Cash, bank and an M-Pesa receipt verified
-- before it was held become active and settle the account. An M-Pesa receipt never verified becomes unverified while
-- verify_mpesa is on, so Pull must still find it, and active with verified_by off while it is off. No exception
-- handler.
create or replace function billing.receipt_assign_to(p_receipt uuid, p_tenant uuid)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_row billing.receipts;
    v_active boolean;
begin
    select * into v_row from billing.receipts r where r.id = p_receipt;
    v_active := v_row.method <> 'mpesa' or v_row.verified_by is not null
                or not coalesce((select s.verify_mpesa from billing.settings s), true);
    update billing.receipts r
    set tenant_id = p_tenant, hold_reason = null,
        state = case when v_active then 'active' else 'unverified' end,
        verified_by = case when v_active and r.method = 'mpesa' and r.verified_by is null then 'off'
                           else r.verified_by end,
        verified_at = case when v_active and r.method = 'mpesa' and r.verified_by is null then now()
                           else r.verified_at end,
        version = r.version + 1
    where r.id = p_receipt;
    if v_active then
        perform billing.account_settle(p_tenant);
    end if;
end $$;
