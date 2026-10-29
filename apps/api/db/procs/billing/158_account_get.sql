-- billing.account_get: a tenant's billing account: its number, the period now, the package and price now and from
-- the next period, its credit and any pause.
-- Callers: rada_api (members with billing_manage; staff with customers_view).
-- Parameters: p_actor, p_tenant.
-- Raises: RD403 from billing.assert_billing_reader; RD404 account_not_found before the account opens (D5).
-- Invariants: read-only. Every figure comes from the rule that bills it:
--  1. The period now is billing.period_at; price_cents is its frozen unit price, only while it is billable.
--  2. package_now is billing.package_at, as feature_enabled reads it (Q14).
--  3. package_next and next_price_cents are billing.period_terms at next_starts_on (override or terms, D3).
--  4. applies_on is when package_next takes over: the newest choice's frozen promise while it is today or later,
--     otherwise next_starts_on (no choice yet, or an upgrade whose cut waited because its terms were lowered before
--     the mark); null while the two packages are the same.
--  5. trial_ends_on is the trial period's end (its ends_on, the first day billed), null with no trial.
--  6. credit_cents is what the tenant's active receipts hold unapplied, on the receipts_open index.
create or replace function billing.account_get(p_actor uuid, p_tenant uuid)
returns billing.account_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_acc billing.accounts;
    v_period billing.periods;
    v_period_id uuid;
    v_trial_ends date;
    v_now text;
    v_next text;
    v_next_price integer;
    v_applies date;
    v_credit bigint;
begin
    perform billing.assert_billing_reader(p_actor, p_tenant);
    select * into v_acc from billing.accounts a where a.tenant_id = p_tenant;
    if not found then
        raise exception 'no billing account yet' using errcode = 'RD404', hint = 'account_not_found';
    end if;

    select x.period_id into v_period_id from billing.period_at(p_tenant, now()) x;
    select * into v_period from billing.periods p where p.id = v_period_id and p.tenant_id = p_tenant;
    select p.ends_on into v_trial_ends from billing.periods p where p.tenant_id = p_tenant and p.kind = 'trial';
    v_now := billing.package_at(p_tenant, now());
    select t.package_code, t.unit_price_cents into v_next, v_next_price
    from billing.period_terms(p_tenant, v_acc.next_starts_on) t;
    if v_next <> v_now then
        select s.applies_on into v_applies
        from billing.subscriptions s where s.tenant_id = p_tenant order by s.from_at desc limit 1;
        if v_applies is null or v_applies < billing.day_of(now()) then
            v_applies := v_acc.next_starts_on;
        end if;
    end if;

    select coalesce(sum(r.amount_cents - r.allocated_cents - r.refunded_cents), 0) into v_credit
    from billing.receipts r
    where r.tenant_id = p_tenant and r.state = 'active' and r.allocated_cents + r.refunded_cents < r.amount_cents;

    return (v_acc.tenant_id, v_acc.account_no, v_trial_ends, v_period.id, v_period.kind, v_period.starts_on,
            v_period.ends_on, v_acc.next_mark_on, v_acc.next_starts_on, v_now, v_next, v_applies,
            case when v_period.kind = 'billable' then v_period.unit_price_cents end, v_next_price, v_credit,
            v_acc.restricted_since, v_acc.restricted_for, v_acc.version)::billing.account_t;
end $$;
