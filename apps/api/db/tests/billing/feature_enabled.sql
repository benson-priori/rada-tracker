reset role;
-- billing.feature_enabled's real body (section 8, spec 7's row), for db/tests/billing/features.sql at the paste.
select plan(16);
select set_config('app.bypass_rls', 'on', true) \gset
select billing.day_of(now()) as today \gset
select tap.mk_user('staff') as staff \gset

create function pg_temp.acct(p_tenant uuid, p_starts date) returns void
language plpgsql as $$
declare
    v_base text := (10000 + nextval('tap.fixture_seq') % 90000)::text;
begin
    insert into billing.accounts(tenant_id, account_no, next_starts_on)
    values (p_tenant, v_base || billing.damm_digit(v_base), p_starts);
end $$;
create function pg_temp.per(p_tenant uuid, p_kind text, p_starts date, p_ends date, p_package text default null,
                            p_features text[] default null) returns uuid
language plpgsql as $$
declare
    v_id uuid;
begin
    insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days,
                                period_days, mark_days, features, skip_reason)
    select p_tenant, p_starts, p_ends, p_kind, p_package,
           case when p_kind = 'billable' then 100000 end, case when p_kind = 'billable' then 7 end,
           case when p_kind = 'billable' then p_ends - p_starts end, case when p_kind = 'billable' then 30 end,
           case when p_kind = 'billable' then p_features end,
           case when p_kind = 'skipped' then 'tenant_suspended' end
    returning id into v_id;
    update billing.accounts set next_starts_on = p_ends where tenant_id = p_tenant;
    return v_id;
end $$;

select tap.mk_tenant('F1') as f1 \gset
select tap.throws_hint(format('select billing.feature_enabled(%L, %L)', :'f1', 'payment'), 'RD400', 'feature_unknown',
                       'an unknown key is refused, so a typo fails in a test');
select ok(billing.feature_enabled(:'f1', 'payments'), 'no account and no choice: Standard''s keys');
select ok(not billing.feature_enabled(:'f1', 'learned_places'), 'so not Premium''s');
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)
values (:'f1', now(), 'premium', 'other', billing.day_of(now()), :'staff');
select ok(billing.feature_enabled(:'f1', 'learned_places'), 'no account yet: the newest choice''s keys');

select tap.mk_tenant('F2') as f2 \gset
select pg_temp.acct(:'f2', date :'today' - 1);
select pg_temp.per(:'f2', 'trial', date :'today' - 1, date :'today' + 5);
select ok(billing.feature_enabled(:'f2', 'reports') and not billing.feature_enabled(:'f2', 'reports_csv'),
          'in the trial with no choice: Standard''s keys');

select tap.mk_tenant('F3') as f3 \gset
select pg_temp.acct(:'f3', date :'today' - 10);
select pg_temp.per(:'f3', 'billable', date :'today' - 10, date :'today' + 20, 'standard', '{payments,reports}') as f3p \gset
select ok(billing.feature_enabled(:'f3', 'payments'), 'a billable period: the keys it froze');
select ok(billing.feature_enabled(:'f3', 'alerts'), 'and its package''s keys now');
select ok(not billing.feature_enabled(:'f3', 'learned_places'), 'but no other package''s');
insert into billing.package_features(package_code, feature) values ('standard', 'learned_places');
select ok(billing.feature_enabled(:'f3', 'learned_places'), 'a key added to the package applies at once');
delete from billing.package_features where package_code = 'standard' and feature in ('reports', 'alerts');
select ok(billing.feature_enabled(:'f3', 'reports'), 'a removed key stays until the next period, from the snapshot');
select ok(not billing.feature_enabled(:'f3', 'alerts'), 'a key neither frozen nor in the package now is off');
insert into billing.invoices(tenant_id, period_id, boundary_on, number, due_on, total_cents)
values (:'f3', :'f3p', date :'today' - 10, 'RD-2026-990001', date :'today' - 3, 100000) returning id as f3i \gset
update billing.accounts set restricted_since = now(), restricted_for = :'f3i' where tenant_id = :'f3';
select ok(not billing.feature_enabled(:'f3', 'payments'), 'paused: Basic''s keys only');

select tap.mk_tenant('F4') as f4 \gset
select pg_temp.acct(:'f4', date :'today' - 40);
select pg_temp.per(:'f4', 'billable', date :'today' - 40, date :'today' - 10, 'premium', '{payments,reports_csv}');
select pg_temp.per(:'f4', 'skipped', date :'today' - 10, date :'today' + 1);
select ok(not billing.feature_enabled(:'f4', 'payments'), 'in a skip: Basic''s keys only');

select tap.mk_tenant('F5') as f5 \gset
select pg_temp.acct(:'f5', date :'today' - 30);
select pg_temp.per(:'f5', 'billable', date :'today' - 30, date :'today', 'premium', '{reports_csv}');
select ok(billing.feature_enabled(:'f5', 'reports_csv'),
          'before the next period is decided, the last one''s keys hold');

select tap.mk_tenant('F6') as f6 \gset
select pg_temp.acct(:'f6', date :'today' - 5);
select pg_temp.per(:'f6', 'billable', date :'today' - 5, date :'today' + 25, 'basic', '{}');
select ok(not billing.feature_enabled(:'f6', 'payments'), 'Basic has none of the keys');
select is(billing.feature_enabled(gen_random_uuid(), 'payments') is not null, true, 'never null, even for no tenant');

select * from finish();
