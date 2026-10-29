-- billing.job_invoice_reminders, with billing.owed_by and billing.intake_drained (sections 4, 6.3 and 9), for
-- db/tests/billing/reminders.sql. The settings are the seed's: steps 2 days before the due date, on it, and 3 and 7
-- days after the clock day, and the pause 14 days after the clock day, all at 08:00 Nairobi. Every instant is fixed
-- and past. Each scenario parks its accounts (next_action_at null) when it ends, so a pass takes only the next one's.
-- The full page runs first, while the transaction has no other subtransaction.
select plan(63);
select set_config('app.bypass_rls', 'on', true) \gset

create function pg_temp.pass(p_at timestamptz, p_limit integer default 50) returns text
language sql as $$
    select (r.taken, r.reminded, r.paused, r.set_aside)::text from billing.job_invoice_reminders(p_limit, p_at) r
$$;

select tap.mk_user('staff') as staff \gset
insert into core.collection_shortcodes(shortcode, kind, label, added_by) values ('400200', 'paybill', 'Rada', :'staff');
select tap.advertise('400200');

create temp table l7_tenants as select tap.mk_tenant('L7 ' || n) as id from generate_series(1, 50) n;
do $$
declare
    v_t uuid;
begin
    for v_t in select id from l7_tenants loop
        perform tap.mk_member(v_t, tap.mk_user('owner_user'), 'owner');
        perform tap.mk_invoice(v_t, 180000, timestamptz '2026-09-01 01:00+03');
        perform billing.account_settle(v_t);
    end loop;
end $$;
select is(pg_temp.pass('2026-09-06 08:00+03'), '(50,50,0,0)', 'a full page of 50 accounts is reminded in one pass');
select pg_stat_clear_snapshot() \gset
select is((select s.subxact_overflowed
           from pg_stat_get_backend_idset() b(id) cross join lateral pg_stat_get_backend_subxact(b.id) s
           where pg_stat_get_backend_pid(b.id) = pg_backend_pid()),
          false, 'one subtransaction an account keeps the page under 64, so no snapshot overflows');
update billing.accounts set next_action_at = null where tenant_id in (select id from l7_tenants);

select tap.throws_hint('select * from billing.job_invoice_reminders(0)', 'RD400', 'limit_invalid',
                       'a page of 0 is refused');
select tap.throws_hint('select * from billing.job_invoice_reminders(51)', 'RD400', 'limit_invalid',
                       'and a page of 51');
select tap.throws_hint($$select * from billing.job_invoice_reminders(50, now() + interval '1 second')$$, 'RD400',
                       'as_of_invalid', 'an instant later than now is refused, so nothing is judged early');

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_invoice(:'a', 180000, '2026-09-01 01:00+03') as ia1 \gset
select billing.account_settle(:'a');
select account_no as acct_a from billing.accounts where tenant_id = :'a' \gset

select is(pg_temp.pass('2026-09-06 07:59+03'), '(0,0,0,0)', 'nothing is taken before the first step''s instant');
select is(pg_temp.pass('2026-09-06 08:00+03'), '(1,1,0,0)',
          'the first step goes out at 08:00 two days before the due date');
select is((select string_agg(n.template || ' ' || n.dedupe_key || ' ' || n.severity || ' ' || (n.user_id = :'owner_a'),
                             ', ')
           from alerts.notifications n where n.tenant_id = :'a'),
          format('billing.invoice_due_soon invoice:%s:d-2 info true', :'ia1'),
          'as one due-soon SMS to the owner, keyed by its day offset');
select is((select n.params from alerts.notifications n where n.tenant_id = :'a'),
          jsonb_build_object('account', :'acct_a', 'amount_cents', 180000, 'due_on', '2026-09-08', 'paybill', '400200'),
          'its params: the account and paybill as strings, the amount as an integer, the date as YYYY-MM-DD');
select is((select reminded_step from billing.invoices where id = :'ia1'), -2, 'reminded_step records the offset sent');
select is(pg_temp.pass('2026-09-06 08:00+03'), '(0,0,0,0)', 'a second pass at the same instant takes nothing');
select is(pg_temp.pass('2026-09-12 09:00+03'), '(1,1,0,0)', 'after downtime one pass sends one step');
select is((select array_agg(n.dedupe_key order by n.id) from alerts.notifications n where n.tenant_id = :'a'),
          array[format('invoice:%s:d-2', :'ia1'), format('invoice:%s:d3', :'ia1')],
          'only the latest step due: the due-day step is never sent late');
select is((select n.template || ' ' || (n.params ->> 'pause_on') from alerts.notifications n
           where n.tenant_id = :'a' and n.dedupe_key like '%:d3'),
          'billing.invoice_overdue 2026-09-22', 'a step after the due date is overdue and names the pause day');
select is((select reminded_step from billing.invoices where id = :'ia1'), 3, 'and reminded_step jumps to it');
select is(pg_temp.pass('2026-09-22 08:29+03'), '(1,1,0,0)',
          'the last step is sent; the pause waits until 30 minutes past 08:00 on day 14');
select is((select restricted_since from billing.accounts where tenant_id = :'a'), null::timestamptz,
          'so nothing is paused yet');

insert into payments.inbox(source, raw, received_at) values ('daraja_billing', '\x7b7d', '2026-09-22 07:00+03')
returning id as stuck \gset
insert into payments.inbox(source, raw, received_at) values ('daraja_c2b', '\x7b7d', '2026-09-22 07:00+03');
select is(pg_temp.pass('2026-09-22 08:30+03'), '(1,0,0,0)',
          'a billing confirmation received before 08:00 and not yet processed holds the pause');
select is((select next_action_at from billing.accounts where tenant_id = :'a'), '2026-09-22 09:00+03'::timestamptz,
          'and the account is looked at again a pass later, never on a repeat of this one');

select tap.mk_tenant('K') as k \gset
select tap.mk_member(:'k', tap.mk_user('owner_user'), 'owner');
insert into billing.accounts(tenant_id, account_no, next_starts_on)
values (:'k', '23456' || billing.damm_digit('23456'), '2026-10-01');
select tap.mk_invoice(:'k', 150000, '2026-10-01 01:00+03') as ik1 \gset
select billing.account_settle(:'k');
select is(pg_temp.pass('2026-10-06 08:00+03', 1), '(1,0,0,0)', 'a page of one takes the blocked account first');
select is(pg_temp.pass('2026-10-06 08:00+03', 1), '(1,1,0,0)',
          'and the repeat reaches the account behind it, so blocked accounts never starve the rest');
update billing.accounts set next_action_at = null where tenant_id = :'k';

update payments.inbox set status = 'accepted' where id = :'stuck';
select is(pg_temp.pass('2026-10-06 08:30+03'), '(1,0,1,0)',
          'once Rada''s own money has drained the pause applies, and a stuck fare row holds nothing');
select ok((select restricted_since = '2026-10-06 08:30+03' and restricted_for = :'ia1'
           from billing.accounts where tenant_id = :'a'),
          'the pause names the invoice and the instant it was judged at');
select is((select n.template || ' ' || n.dedupe_key || ' ' || n.severity from alerts.notifications n
           where n.tenant_id = :'a' and n.template = 'billing.features_paused'),
          format('billing.features_paused account:%s:paused:%s:%s warning', :'a', :'ia1',
                 extract(epoch from timestamptz '2026-10-06 08:30+03')::bigint),
          'one paused SMS, a warning, keyed by the account, the invoice and the pause instant');
select is((select n.params from alerts.notifications n
           where n.tenant_id = :'a' and n.template = 'billing.features_paused'),
          jsonb_build_object('account', :'acct_a', 'amount_cents', 180000, 'paybill', '400200'),
          'naming what is owed by the pause day');
select ok(exists (select 1 from audit.log l
                  where l.tenant = :'a' and l.what = 'billing.features_paused' and l.meta ->> 'invoice' = :'ia1')
          and exists (select 1 from core.events e
                      where e.aggregate = 'account:' || :'a' and e.type = 'billing.features_paused'),
          'audited, with the event');
select is((select next_action_at from billing.accounts where tenant_id = :'a'), null::timestamptz,
          'paused with no step left, the account has nothing more to do');
select is(pg_temp.pass('2026-10-06 08:30+03'), '(0,0,0,0)', 'and is not taken again');
update billing.invoices set paid_cents = total_cents, status = 'paid' where id = :'ia1';
select billing.account_settle(:'a');
select is((select restricted_since from billing.accounts where tenant_id = :'a'), null::timestamptz,
          'paid, the pause lifts');
update billing.invoices set paid_cents = 0, status = 'open' where id = :'ia1';
select billing.account_settle(:'a');
select is(pg_temp.pass('2026-10-07 08:30+03'), '(1,0,1,0)',
          'a reversal reopens the invoice, and the account pauses again on it');
select is((select array_agg(n.dedupe_key order by n.id) from alerts.notifications n
           where n.tenant_id = :'a' and n.template = 'billing.features_paused'),
          array[format('account:%s:paused:%s:%s', :'a', :'ia1',
                       extract(epoch from timestamptz '2026-10-06 08:30+03')::bigint),
                format('account:%s:paused:%s:%s', :'a', :'ia1',
                       extract(epoch from timestamptz '2026-10-07 08:30+03')::bigint)],
          'with a second SMS, keyed by its own pause instant, so the dedupe never swallows it');
update billing.accounts set next_action_at = null where tenant_id = :'a';

select tap.mk_tenant('C') as c \gset
select tap.mk_member(:'c', tap.mk_user('owner_user'), 'owner');
select tap.mk_invoice(:'c', 180000, '2026-10-09 10:00+03') as ic1 \gset
select tap.mk_invoice(:'c', 150000, '2026-10-09 10:01+03') as ic2 \gset
update billing.invoices set paid_cents = 50000 where id = :'ic2';
update billing.invoices set reminded_step = 0 where tenant_id = :'c';
select billing.account_settle(:'c');
select account_no as acct_c from billing.accounts where tenant_id = :'c' \gset

select is((select array_agg(clock_on order by boundary_on) from billing.invoices where tenant_id = :'c'),
          array[date '2026-10-09', date '2026-10-09'],
          'invoices issued after their due dates count their clock from the issue day');
select is(array[billing.owed_by(:'c', '2026-09-07'), billing.owed_by(:'c', '2026-09-08'),
                billing.owed_by(:'c', '2026-10-08')],
          array[0, 180000, 280000]::bigint[], 'owed_by: the outstanding on open invoices due by the day');
select is(pg_temp.pass('2026-10-12 08:00+03'), '(1,1,0,0)',
          'a late invoice''s first step after its due date comes 3 days after its issue day');
select is((select n.params from alerts.notifications n where n.tenant_id = :'c'),
          jsonb_build_object('account', :'acct_c', 'amount_cents', 280000, 'due_on', '2026-09-08', 'paybill', '400200',
                             'pause_on', '2026-10-23'),
          'naming everything due by the step''s day, and the pause 14 days after the issue day');
select is(pg_temp.pass('2026-10-22 09:00+03'), '(1,1,0,0)',
          'its last step is sent, and nothing pauses 14 days after the due date');
select is((select count(*)::integer from alerts.notifications n
           where n.tenant_id = :'c' and n.dedupe_key like format('invoice:%s:%%', :'ic2')),
          0, 'the newer invoice''s steps wait while the older one is open');
select is(pg_temp.pass('2026-10-23 08:30+03'), '(1,0,1,0)', 'the pause falls 14 days after the issue day');
select is((select restricted_for from billing.accounts where tenant_id = :'c'), :'ic1'::uuid,
          'naming the older invoice');
select is((select (n.params ->> 'amount_cents')::bigint from alerts.notifications n
           where n.tenant_id = :'c' and n.template = 'billing.features_paused'),
          280000::bigint, 'and asking for everything due by the pause day');
update billing.accounts set next_action_at = null where tenant_id = :'c';

select tap.mk_tenant('B') as b \gset
select tap.mk_member(:'b', tap.mk_user('owner_user'), 'owner');
select tap.mk_invoice(:'b', 180000, '2026-09-01 01:00+03') as ib1 \gset
select tap.mk_invoice(:'b', 180000, '2026-09-01 01:00+03') as ib2 \gset
select tap.mk_invoice(:'b', 180000, '2026-09-01 01:00+03') as ib3 \gset
select billing.account_settle(:'b');
select is(pg_temp.pass('2026-09-06 08:00+03'), '(1,1,0,0)', 'three open invoices: one account, one reminder');
select is(pg_temp.pass('2026-09-08 08:00+03'), '(1,1,0,0)', 'and one on the next step''s day');
select is((select array_agg(n.dedupe_key order by n.id) from alerts.notifications n where n.tenant_id = :'b'),
          array[format('invoice:%s:d-2', :'ib1'), format('invoice:%s:d0', :'ib1')],
          'both for the invoice due first');
update billing.invoices set due_on = '2026-09-18' where id = :'ib1';
select billing.account_settle(:'b');
update billing.accounts set next_action_at = '2026-09-17 08:00+03' where tenant_id = :'b';
select is(pg_temp.pass('2026-09-17 08:00+03'), '(1,0,0,0)',
          'after an extension no step repeats: the new date''s due-soon is not sent again');
select is(pg_temp.pass('2026-09-21 08:00+03'), '(1,1,0,0)', 'the steps still ahead follow the new date');
select is((select n.dedupe_key || ' ' || (n.params ->> 'due_on') from alerts.notifications n
           where n.tenant_id = :'b' order by n.id desc limit 1),
          format('invoice:%s:d3 2026-09-18', :'ib1'), 'an overdue step 3 days after the new due date');
update billing.accounts set next_action_at = null where tenant_id = :'b';

select tap.mk_tenant('F') as f \gset
select tap.mk_member(:'f', tap.mk_user('owner_user'), 'owner');
select tap.mk_invoice(:'f', 180000, '2026-09-01 01:00+03') as if1 \gset
select billing.account_settle(:'f');
select tap.mk_tenant('G') as g \gset
select tap.mk_member(:'g', tap.mk_user('owner_user'), 'owner');
select tap.mk_invoice(:'g', 180000, '2026-09-01 01:00+03') as ig1 \gset
select billing.account_settle(:'g');
create function billing.tap_poison() returns trigger language plpgsql set search_path = pg_catalog
as $$ begin raise exception 'poisoned' using errcode = 'RD599', hint = 'tap_poison'; end $$;
create trigger tap_poison before update on billing.invoices for each row when (new.tenant_id = :'f')
execute function billing.tap_poison();
reset role;
select is(pg_temp.pass('2026-09-06 08:00+03'), '(2,1,0,1)',
          'one failing account is set aside and the rest of the page goes on');
select is((select e.job || ' ' || e.sqlstate || ' ' || e.hint || ' ' || e.attempts
           from billing.account_errors e where e.tenant_id = :'f'),
          'remind RD599 tap_poison 1', 'with its job, code and hint');
select ok((select a.next_action_at = e.retry_at and e.retry_at > now()
           from billing.accounts a join billing.account_errors e using (tenant_id) where a.tenant_id = :'f'),
          'and its next action moves to the retry, so it takes no page slot meanwhile');
select is((select reminded_step from billing.invoices where id = :'if1'), -32, 'its work is rolled back alone');
drop trigger tap_poison on billing.invoices;
update billing.accounts set next_action_at = '2026-09-06 08:00+03' where tenant_id = :'f';
select is(pg_temp.pass('2026-09-06 08:00+03'), '(0,0,0,0)',
          'a set-aside account is skipped until its retry time, whatever next_action_at says');
update billing.account_errors
set first_at = now() - interval '2 hours', last_at = now() - interval '2 hours', retry_at = now() - interval '1 hour'
where tenant_id = :'f';
select is(pg_temp.pass('2026-09-06 08:00+03'), '(1,1,0,0)', 'once its retry time passes it is processed');
select is((select count(*)::integer from billing.account_errors where tenant_id = :'f'), 0, 'and its row goes');

select tap.advertise('400200', false);
update billing.accounts set next_action_at = null where tenant_id in (:'f', :'g');
select is(pg_temp.pass('2026-09-08 08:00+03'), '(0,0,0,0)', 'with nothing due, no advertised paybill raises nothing');
update billing.accounts set next_action_at = '2026-09-08 08:00+03' where tenant_id = :'g';
select tap.throws_hint($$select * from billing.job_invoice_reminders(50, '2026-09-08 08:00+03')$$, 'RD409',
                       'paybill_unset',
                       'with an account due and no paybill advertised the pass stops: nothing goes out without a '
                       'way to pay');
select tap.advertise('400200');
update billing.accounts set next_action_at = null where tenant_id = :'g';

select tap.mk_tenant('D1') as d1 \gset
select tap.mk_tenant('D2') as d2 \gset
select ok(billing.intake_drained(:'d1', '2026-10-10 08:00+03'),
          'with only a stuck fare row on its way, a pause may apply');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state)
values ('TAPDRAIN1', 'daraja_billing', 100000, '2026-10-10 08:00:10+03', '2026-10-10', '400200', 'collection')
returning id as p1 \gset
select ok(billing.intake_drained(:'d1', '2026-10-10 08:00+03'), 'a collection paid after the instant holds nothing');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state)
values ('TAPDRAIN2', 'daraja_billing', 100000, '2026-10-10 07:59:50+03', '2026-10-10', '400200', 'collection')
returning id as p2 \gset
select is(array[billing.intake_drained(:'d1', '2026-10-10 08:00+03'),
                billing.intake_drained(:'d2', '2026-10-10 08:00+03')],
          array[false, false],
          'a collection paid 10 seconds before the instant with no receipt yet holds every tenant''s pause');
insert into billing.receipts(method, payment_id, reference, amount_cents, paid_at, state, hold_reason)
values ('mpesa', :'p1', 'TAPDRAIN1', 100000, '2026-10-10 08:00:10+03', 'held', 'reference_invalid'),
       ('mpesa', :'p2', 'TAPDRAIN2', 100000, '2026-10-10 07:59:50+03', 'held', 'reference_invalid');
update payments.payments set receipted_at = now() where id in (:'p1', :'p2');
select ok(billing.intake_drained(:'d1', '2026-10-10 08:00+03'),
          'once it has a receipt, even one held for a bad account number, it holds nothing');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state)
values ('TAPDRAIN3', 'daraja_billing', 100000, '2026-10-10 07:00+03', '2026-10-10', '400200', 'collection')
returning id as p3 \gset
insert into billing.receipts(tenant_id, method, payment_id, reference, amount_cents, paid_at, state)
values (:'d1', 'mpesa', :'p3', 'TAPDRAIN3', 100000, '2026-10-10 07:00+03', 'unverified');
update payments.payments set receipted_at = now() where id = :'p3';
select is(array[billing.intake_drained(:'d1', '2026-10-10 08:00+03'),
                billing.intake_drained(:'d2', '2026-10-10 08:00+03')],
          array[false, true], 'an unverified receipt holds its own tenant''s pause and no other');
select ok(billing.intake_drained(:'d1', '2026-10-10 06:00+03'), 'and only a pause from after it was paid');
insert into payments.inbox(source, raw, status, received_at)
values ('daraja_billing', '\x7b7d', 'parsed', '2026-10-10 07:59+03') returning id as parsed \gset
select ok(not billing.intake_drained(:'d2', '2026-10-10 08:00+03'),
          'a billing confirmation parsed but not yet a payment holds every pause');
update payments.inbox set status = 'accepted' where id = :'parsed';
insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state, recorded_by)
values (:'d2', 'cash', 'TAPCASH1', 100000, '2026-10-10 07:00+03', 'pending', :'staff');
select ok(not billing.intake_drained(:'d2', '2026-10-10 08:00+03'),
          'a staff entry waiting for a second person holds its tenant''s pause');

select * from finish();
