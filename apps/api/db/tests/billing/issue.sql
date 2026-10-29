reset role;
-- billing.job_issue_invoices (sections 3, 3.6, 6.1), for db/tests/billing/issue.sql. Six tenants, all linked before
-- billing starts on 2026-09-01 with a one-day trial: A on basic (arrears), K suspended over its second start (a skip
-- that grows), M, U and S on a 90-day Standard (an addition at the mark, an upgrade cut, a mark passed while
-- suspended), and P set aside once and caught up later. Every instant is fixed and past.
select plan(60);
select set_config('app.bypass_rls', 'on', true) \gset

create function pg_temp.pass(p_at timestamptz, p_limit integer default 50) returns text
language sql as $$
    select (r.opened, r.decided, r.issued, r.set_aside)::text from billing.job_issue_invoices(p_limit, p_at) r
$$;
create function pg_temp.ten(p_name text) returns uuid
language plpgsql as $$
declare
    v_t uuid := tap.mk_tenant(p_name);
begin
    insert into tenancy.tenant_status_log(tenant_id, from_at, status) values (v_t, '2026-01-01 00:00+03', 'active');
    perform tap.mk_member(v_t, tap.mk_user('owner_user'), 'owner');
    return v_t;
end $$;
create function pg_temp.veh(p_tenant uuid, p_plate text, p_imei text, p_from timestamptz, p_to timestamptz default null)
returns uuid
language plpgsql as $$
declare
    v_id uuid;
begin
    insert into fleet.vehicles(tenant_id, plate) values (p_tenant, p_plate) returning id into v_id;
    insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to)
    values (p_tenant, v_id, p_imei, p_from, p_to);
    return v_id;
end $$;
create function pg_temp.inv(p_tenant uuid, p_on date) returns billing.invoices
language sql as $$ select i from billing.invoices i where i.tenant_id = p_tenant and i.boundary_on = p_on $$;
create function pg_temp.sms(p_tenant uuid) returns text[]
language sql as $$
    select coalesce(array_agg(n.template || ' ' || (n.params ->> 'amount_cents') || ' ' || (n.params ->> 'due_on')
                              order by n.id), '{}')
    from alerts.notifications n where n.tenant_id = p_tenant and n.template = 'billing.invoice_issued'
$$;

select tap.mk_user('staff') as staff \gset
insert into core.collection_shortcodes(shortcode, kind, label, added_by) values ('400200', 'paybill', 'Rada', :'staff');
select tap.advertise('400200');
alter table billing.settings disable trigger settings_guard;
update billing.settings set billing_from = '2026-09-01 00:00+03', trial_days = 1 where id;
alter table billing.settings enable trigger settings_guard;
alter table billing.package_terms disable trigger package_terms_stamp;
insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days, set_by, set_at)
values ('standard', '2026-08-01 00:00+03', 180000, 90, 7, :'staff', '2026-08-01 00:00+03');
alter table billing.package_terms enable trigger package_terms_stamp;

select pg_temp.ten('A') as a \gset
select pg_temp.ten('K') as k \gset
select pg_temp.ten('M') as m \gset
select pg_temp.ten('U') as u \gset
select pg_temp.ten('S') as s \gset
select pg_temp.ten('P') as p \gset
insert into tenancy.tenant_status_log(tenant_id, from_at, status) values
    (:'k', '2026-09-20 10:00+03', 'suspended'), (:'k', '2026-10-05 14:00+03', 'active'),
    (:'s', '2026-09-28 10:00+03', 'suspended'), (:'s', '2026-10-10 10:00+03', 'active');
alter table billing.subscriptions disable trigger subscriptions_stamp;
insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by, set_at) values
    (:'m', '2026-08-01 00:00+03', 'standard', 'other', '2026-08-01', :'staff', '2026-08-01 00:00+03'),
    (:'u', '2026-08-01 00:00+03', 'standard', 'other', '2026-08-01', :'staff', '2026-08-01 00:00+03'),
    (:'s', '2026-08-01 00:00+03', 'standard', 'other', '2026-08-01', :'staff', '2026-08-01 00:00+03'),
    (:'u', '2026-09-15 00:00+03', 'premium', 'upgrade', '2026-10-02', :'staff', '2026-09-15 00:00+03');
alter table billing.subscriptions enable trigger subscriptions_stamp;

select pg_temp.veh(:'a', 'KAA 101A', '351000000000001', '2026-08-10 09:00+03') as a1 \gset
select pg_temp.veh(:'a', 'KAA 102A', '351000000000002', '2026-08-20 09:00+03', '2026-08-25 09:00+03') as a2 \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from)
values (:'a', :'a2', '351000000000003', '2026-09-10 09:00+03');
select pg_temp.veh(:'a', 'KAA 103A', '351000000000004', '2026-09-15 09:00+03') as a3 \gset
select pg_temp.veh(:'k', 'KBB 201B', '351000000000011', '2026-08-12 09:00+03') as k1 \gset
select pg_temp.veh(:'m', 'KCC 301C', '351000000000021', '2026-08-12 09:00+03') as m1 \gset
select pg_temp.veh(:'m', 'KCC 302C', '351000000000022', '2026-09-20 09:00+03') as m2 \gset
select pg_temp.veh(:'m', 'KCC 303C', '351000000000023', '2026-08-15 09:00+03', '2026-08-20 09:00+03') as m3 \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from)
values (:'m', :'m3', '351000000000024', '2026-09-25 09:00+03');
select pg_temp.veh(:'u', 'KDD 401D', '351000000000031', '2026-08-12 09:00+03') as u1 \gset
select pg_temp.veh(:'s', 'KEE 501E', '351000000000041', '2026-08-12 09:00+03') as s1 \gset
select pg_temp.veh(:'s', 'KEE 502E', '351000000000042', '2026-09-20 09:00+03') as s2 \gset
select pg_temp.veh(:'p', 'KFF 601F', '351000000000051', '2026-08-12 09:00+03') as p1 \gset

-- the arguments
select tap.throws_hint($$ select billing.job_issue_invoices(0) $$, 'RD400', 'limit_invalid', 'a limit of 0 is refused');
select tap.throws_hint($$ select billing.job_issue_invoices(51) $$, 'RD400', 'limit_invalid', 'and one of 51');
select tap.throws_hint($$ select billing.job_issue_invoices(50, now() + interval '1 hour') $$, 'RD400', 'as_of_invalid',
                       'nothing is judged at a later instant than now');

-- opening
select is(pg_temp.pass('2026-08-31 23:50+03'), '(0,0,0,0)', 'no account opens before billing_from');
select is(pg_temp.pass('2026-09-01 00:20+03'), '(6,0,0,0)', 'each tenant linked by then opens, nothing is due yet');
select is(pg_temp.pass('2026-09-01 00:20+03'), '(0,0,0,0)', 'a repeat opens nothing');
select is((select a.next_starts_on from billing.accounts a where a.tenant_id = :'a'), date '2026-09-02',
          'the first start is the trial''s end');
select is((select array_agg(p.kind || ' ' || p.starts_on || ' ' || p.ends_on) from billing.periods p
           where p.tenant_id = :'a'), array['trial 2026-09-01 2026-09-02'],
          'the trial runs from billing''s start, later than the first link');
select ok((select a.account_no ~ '^[1-9][0-9]{5}$' and billing.damm_ok(a.account_no)
           from billing.accounts a where a.tenant_id = :'a'), 'the account number: six digits with a Damm check');
select is((select count(*)::integer from audit.log l where l.tenant = :'a' and l.what = 'billing.account_opened'), 1,
          'opening is audited once');

-- the settle window, and a set-aside account
select is(pg_temp.pass('2026-09-02 00:10+03'), '(0,0,0,0)', 'a start is not decided within issue_settle of its 00:00');
select tap.advertise('400200', false);
select tap.throws_hint($$ select pg_temp.pass('2026-09-02 00:20+03') $$, 'RD409', 'paybill_unset',
                       'nothing is issued while no paybill is advertised');
select tap.advertise('400200');
create function tap.poison() returns trigger language plpgsql as $$
begin
    raise exception 'poisoned' using errcode = 'RD409', hint = 'test_poison';
end $$;
select format($f$create trigger poison before insert on billing.invoices for each row
                 when (new.tenant_id = %L::uuid) execute function tap.poison()$f$, :'p') as ddl \gset
:ddl;

select is(pg_temp.pass('2026-09-02 00:20+03'), '(0,5,5,1)', 'the first starts: five issued, one set aside alone');
select is((select e.job || ' ' || e.sqlstate || ' ' || e.hint || ' ' || e.attempts from billing.account_errors e
           where e.tenant_id = :'p'), 'issue RD409 test_poison 1', 'the account is set aside with its code and hint');
select is((select a.next_starts_on from billing.accounts a where a.tenant_id = :'p'), date '2026-09-02',
          'and its pick is rolled back alone');
select is(pg_temp.pass('2026-09-02 00:20+03'), '(0,0,0,0)', 'a set-aside account is skipped until its retry');

select is((select p.kind || ' ' || p.package_code || ' ' || p.unit_price_cents || ' ' || p.period_days || ' '
                  || p.ends_on || ' ' || p.features::text
           from billing.periods p where p.tenant_id = :'a' and p.starts_on = '2026-09-02'),
          'billable basic 100000 30 2026-10-02 {}', 'a billable period freezes the terms at its start');
select is((select i.total_cents || ' ' || i.due_on || ' ' || i.status || ' ' || i.reminded_step
           from pg_temp.inv(:'a', '2026-09-02') i), '100000 2026-09-09 open 0',
          'its invoice: the advance line, due 7 days on, steps up to the issue day marked sent');
select ok((select i.number ~ '^RD-2026-[0-9]{6,12}$' from pg_temp.inv(:'a', '2026-09-02') i),
          'the number is RD-, the start''s year and the sequence');
select is((select array_agg(l.kind || ' ' || l.plate order by l.plate) from billing.invoice_lines l
           where l.invoice_id = (pg_temp.inv(:'a', '2026-09-02')).id), array['advance KAA 101A'],
          'only the vehicle linked at 00:00 is on it');
select is((select a.next_starts_on || ' ' || a.block_from || ' ' || coalesce(a.next_mark_on::text, '-')
           from billing.accounts a where a.tenant_id = :'a'), '2026-10-02 2026-09-02 -',
          'the account moves to the period''s end, its block to its start, no mark in 30 days');
select is(pg_temp.sms(:'a'), array['billing.invoice_issued 100000 2026-09-09'], 'one issued SMS, for the amount due');
select is((select n.dedupe_key from alerts.notifications n where n.tenant_id = :'a'),
          'invoice:' || (pg_temp.inv(:'a', '2026-09-02')).id || ':issued', 'keyed by the invoice');
select is((select a.next_starts_on || ' ' || a.block_from || ' ' || a.next_mark_on
           from billing.accounts a where a.tenant_id = :'m'), '2026-12-01 2026-09-02 2026-10-02',
          'a 90-day period has its first mark 30 days in');
select is((select p.package_code || ' ' || p.period_days || ' ' || p.mark_days || ' ' || p.features::text
           from billing.periods p where p.tenant_id = :'m' and p.kind = 'billable'),
          'standard 90 30 {alerts,payments,reports}', 'and freezes the mark length and the package''s keys');
select is((select a.next_action_at is not null from billing.accounts a where a.tenant_id = :'a'), true,
          'settle ran: the reminders job has a next step');

-- the second boundary: arrears, a skip, an addition, an upgrade cut, a mark passed while suspended
select is(pg_temp.pass('2026-10-02 00:20+03'), '(0,5,2,0)', 'a start, a skip, a mark, a cut and a passed mark');
select is((select array_agg(l.kind || ' ' || l.plate || ' ' || l.from_on || ' ' || l.amount_cents
                            order by l.kind, l.plate)
           from billing.invoice_lines l where l.invoice_id = (pg_temp.inv(:'a', '2026-10-02')).id),
          array['advance KAA 101A 2026-10-02 100000', 'advance KAA 102A 2026-10-02 100000',
                'advance KAA 103A 2026-10-02 100000', 'arrears KAA 102A 2026-09-02 100000'],
          'arrears for the vehicle relinked inside the block, not for the new one');
select is((select l.period_id from billing.invoice_lines l
           where l.invoice_id = (pg_temp.inv(:'a', '2026-10-02')).id and l.kind = 'arrears'),
          (select p.id from billing.periods p where p.tenant_id = :'a' and p.starts_on = '2026-09-02'),
          'the arrears line belongs to the period before');
select is(pg_temp.sms(:'a'), array['billing.invoice_issued 100000 2026-09-09', 'billing.invoice_issued 500000 2026-10-09'],
          'the second SMS asks for everything due by its due date');
select is((select array_agg(p.kind || ' ' || p.starts_on || ' ' || p.ends_on || ' ' || coalesce(p.skip_reason, '-')
                            order by p.starts_on)
           from billing.periods p where p.tenant_id = :'k' and p.starts_on >= '2026-10-02'),
          array['skipped 2026-10-02 2026-10-03 tenant_suspended'],
          'not active at its start: a skip through the last day the run may decide');
select is((select count(*)::integer from billing.invoices i where i.tenant_id = :'k'), 1, 'and no invoice');
select is((select array_agg(l.kind || ' ' || l.plate || ' ' || l.from_on || ' ' || l.to_on || ' ' || l.amount_cents
                            order by l.plate)
           from billing.invoice_lines l where l.invoice_id = (pg_temp.inv(:'m', '2026-10-02')).id),
          array['addition KCC 302C 2026-10-02 2026-12-01 120000', 'addition KCC 303C 2026-09-02 2026-12-01 180000'],
          'at a mark: a new vehicle pays from the mark, a relinked one from the block''s start, by the day');
select is((select i.period_id || ' ' || i.due_on from pg_temp.inv(:'m', '2026-10-02') i),
          (select p.id || ' 2026-10-09' from billing.periods p where p.tenant_id = :'m' and p.kind = 'billable'),
          'the mark''s invoice is in the running period, due mark + due_days');
select is((select a.block_from || ' ' || a.next_mark_on from billing.accounts a where a.tenant_id = :'m'),
          '2026-10-02 2026-11-01', 'the block moves to the mark, and the next mark is 30 days on');
select is(pg_temp.sms(:'m'), array['billing.invoice_issued 180000 2026-09-09', 'billing.invoice_issued 480000 2026-10-09'],
          'an SMS for the mark''s invoice too');
select is((select p.ends_on || ' ' || p.cut_reason from billing.periods p where p.tenant_id = :'u' and p.kind = 'billable'),
          '2026-10-02 upgrade', 'an upgrade since the start cuts the period back to the mark');
select is((select array_agg(c.amount_cents || ' ' || c.reason || ' ' || coalesce(c.created_by::text, 'system'))
           from billing.credit_notes c where c.tenant_id = :'u'), array['120000 period_cut system'],
          'and credits the unused days, rounded down, as the system');
select is((select i.credited_cents || ' ' || i.status from pg_temp.inv(:'u', '2026-09-02') i), '120000 open',
          'on the period''s invoice');
select is((select a.next_starts_on || ' ' || coalesce(a.next_mark_on::text, '-') || ' ' || a.block_from
           from billing.accounts a where a.tenant_id = :'u'), '2026-10-02 - 2026-09-02',
          'the next start is the cut, and the last block stays for arrears');
select is((select count(*)::integer from billing.invoices i where i.tenant_id = :'u'), 1, 'the cut issues nothing');
select is((select a.next_mark_on || ' ' || a.block_from from billing.accounts a where a.tenant_id = :'s'),
          '2026-11-01 2026-09-02', 'a mark passed while suspended decides nothing and keeps the block');
select is((select count(*)::integer from billing.invoices i where i.tenant_id = :'s'), 1, 'so no invoice either');
select is((select count(*)::integer from audit.log l where l.tenant = :'s' and l.what = 'billing.mark_passed'), 1,
          'the passed mark is audited');

select is(pg_temp.pass('2026-10-02 00:20+03'), '(0,1,1,0)', 'the cut''s new period is decided at the next pick');
select is((select p.package_code || ' ' || p.starts_on || ' ' || p.ends_on from billing.periods p
           where p.tenant_id = :'u' and p.starts_on = '2026-10-02'), 'premium 2026-10-02 2026-11-01',
          'on the new package, at its full length');
select is(pg_temp.sms(:'u'), array['billing.invoice_issued 180000 2026-09-09', 'billing.invoice_issued 310000 2026-10-09'],
          'its SMS counts the cut invoice''s rest');

-- a skip that grows, then the return
select is(pg_temp.pass('2026-10-03 00:20+03'), '(0,1,0,0)', 'a skip still suspended at its end grows');
select is(pg_temp.pass('2026-10-06 00:20+03'), '(0,1,0,0)', 'to the first midnight the tenant is active, in one pick');
select is((select array_agg(p.kind || ' ' || p.starts_on || ' ' || p.ends_on order by p.starts_on)
           from billing.periods p where p.tenant_id = :'k' and p.starts_on >= '2026-10-02'),
          array['skipped 2026-10-02 2026-10-06'], 'one skip row, grown');
select is(pg_temp.pass('2026-10-06 00:20+03'), '(0,1,1,0)', 'the return is a new anchor');
select is((select p.kind || ' ' || p.ends_on from billing.periods p where p.tenant_id = :'k' and p.starts_on = '2026-10-06'),
          'billable 2026-11-05', 'a full period from the return');
select is((select count(*)::integer from billing.invoice_lines l
           where l.invoice_id = (pg_temp.inv(:'k', '2026-10-06')).id and l.kind = 'arrears'), 0,
          'no arrears across a skip');

-- the set-aside account is retried and catches up with one SMS
drop trigger poison on billing.invoices;
update billing.account_errors
set first_at = now() - interval '2 seconds', last_at = now() - interval '2 seconds',
    retry_at = now() - interval '1 second'
where tenant_id = :'p';
select is(pg_temp.pass('2026-10-20 00:20+03'), '(0,1,1,0)', 'after its retry, one boundary per pick');
select is((select count(*)::integer from billing.account_errors e where e.tenant_id = :'p'), 0,
          'its set-aside row goes once it is processed');
select is(pg_temp.sms(:'p'), '{}'::text[], 'an older period in a catch-up is issued silently');
select is(pg_temp.pass('2026-10-20 00:20+03'), '(0,1,1,0)', 'the next pick decides the current period');
select is(pg_temp.sms(:'p'), array['billing.invoice_issued 200000 2026-10-09'],
          'one SMS, for the newest, asking for everything due');
select is((select array_agg(i.reminded_step order by i.boundary_on) from billing.invoices i where i.tenant_id = :'p'),
          array[0, 0], 'steps on or before the issue day are marked sent; those after the clock day wait');
select is(pg_temp.pass('2026-10-20 00:20+03'), '(0,0,0,0)', 'and then nothing is due');

select * from finish();
