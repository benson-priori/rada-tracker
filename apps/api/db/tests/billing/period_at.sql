-- billing.period_at: the decided period holding a tenant's Nairobi day of an instant, its start day in and its end
-- day out, and only that tenant's.
select plan(13);
select set_config('app.bypass_rls', 'on', true) \gset
select billing.day_of(now()) as today \gset

create function pg_temp.acct(p_tenant uuid, p_starts date) returns void
language plpgsql as $$
declare
    v_base text := (10000 + nextval('tap.fixture_seq') % 90000)::text;
begin
    insert into billing.accounts(tenant_id, account_no, next_starts_on)
    values (p_tenant, v_base || billing.damm_digit(v_base), p_starts);
end $$;
create function pg_temp.per(p_tenant uuid, p_kind text, p_starts date, p_ends date) returns uuid
language plpgsql as $$
declare
    v_id uuid;
begin
    insert into billing.periods(tenant_id, starts_on, ends_on, kind, package_code, unit_price_cents, due_days,
                                period_days, mark_days, features, skip_reason)
    select p_tenant, p_starts, p_ends, p_kind,
           case when p_kind = 'billable' then 'standard' end, case when p_kind = 'billable' then 100000 end,
           case when p_kind = 'billable' then 7 end, case when p_kind = 'billable' then p_ends - p_starts end,
           case when p_kind = 'billable' then 30 end, case when p_kind = 'billable' then '{}'::text[] end,
           case when p_kind = 'skipped' then 'tenant_suspended' end
    returning id into v_id;
    update billing.accounts set next_starts_on = p_ends where tenant_id = p_tenant;
    return v_id;
end $$;

select tap.mk_tenant('PA0') as p0 \gset
select is((select count(*) from billing.period_at(:'p0', now())), 0::bigint, 'no account: no row');

select tap.mk_tenant('PA1') as p1 \gset
select pg_temp.acct(:'p1', date :'today' - 40);
select pg_temp.per(:'p1', 'trial', date :'today' - 40, date :'today' - 30) as p1t \gset
select pg_temp.per(:'p1', 'billable', date :'today' - 30, date :'today') as p1b \gset
select pg_temp.per(:'p1', 'skipped', date :'today', date :'today' + 5) as p1s \gset
select tap.mk_tenant('PA2') as p2 \gset
select pg_temp.acct(:'p2', date :'today' - 3);
select pg_temp.per(:'p2', 'trial', date :'today' - 3, date :'today' + 4) as p2t \gset

select is((select count(*) from billing.period_at(:'p1', billing.day_start(date :'today' - 40) - interval '1 second')),
          0::bigint, 'before the first period: no row');
select is((select x.period_id from billing.period_at(:'p1', billing.day_start(date :'today' - 40)) x), :'p1t'::uuid,
          'the first period holds its start day from 00:00 Nairobi');
select is((select x.kind from billing.period_at(:'p1', billing.day_start(date :'today' - 35)) x), 'trial',
          'inside a period: its kind');
select is((select x.period_id from billing.period_at(:'p1', billing.day_start(date :'today' - 30) - interval '1 second') x),
          :'p1t'::uuid, 'the last second of a period''s last day is still that period');
select is((select x.period_id from billing.period_at(:'p1', billing.day_start(date :'today' - 30)) x), :'p1b'::uuid,
          'its end day belongs to the next period');
select is((select x.period_id from billing.period_at(:'p1', billing.day_start(date :'today' - 30) + interval '1 hour') x),
          :'p1b'::uuid, 'days are Nairobi''s: 01:00 Nairobi, still the previous UTC date, is the new day');
select is((select (x.starts_on, x.ends_on)::text from billing.period_at(:'p1', billing.day_start(date :'today' - 10)) x),
          (date :'today' - 30, date :'today')::text, 'the row carries the period''s own days');
select is((select x.kind from billing.period_at(:'p1', now()) x), 'skipped', 'a skip is a decided period too');
select is((select x.period_id from billing.period_at(:'p1', billing.day_start(date :'today' + 5) - interval '1 second') x),
          :'p1s'::uuid, 'the tail holds up to its end');
select is((select count(*) from billing.period_at(:'p1', billing.day_start(date :'today' + 5))), 0::bigint,
          'past the tail, before the next period is decided: no row');
select is((select x.period_id from billing.period_at(:'p2', now()) x), :'p2t'::uuid, 'only the tenant''s own periods');
select is((select count(*) from billing.period_at(:'p1', null)), 0::bigint, 'a null instant: no row');
