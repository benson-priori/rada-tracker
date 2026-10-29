-- Pull Transactions (sections 5.2 and 6.6) on db's real tables and adapters' money-in block, for
-- db/tests/billing/pull.sql. Confirmations come through the inbox and the receipt job, as in money_in.sql.
set constraints all immediate;
select plan(172);

select tap.staff_trust(tap.mk_user('staff', 'super')) as s1 \gset
select tap.staff_trust(tap.mk_user('staff', 'super')) as s2 \gset
select tap.staff_trust(tap.mk_user('staff', 'finance')) as fin \gset
select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
insert into billing.accounts(tenant_id, account_no, next_starts_on)
values (:'a', '123459', '2026-09-01'), (:'b', '234564', '2026-10-01');
select tap.mk_invoice(:'a', 100000) as ia1 \gset
select core.collection_shortcode_add(:'s1', '4123456', 'paybill', 'Main');
select core.collection_shortcode_add(:'s1', '4123457', 'paybill', 'Second');
select core.collection_shortcode_add(:'s1', '4123459', 'paybill', 'Quiet');
select core.collection_shortcode_add(:'s1', '512345', 'till', 'Till');
insert into core.collection_shortcodes(shortcode, kind, label, added_by, added_at, retire_asked_by, retire_asked_at,
                                       retire_approved_by, retired_at)
values ('4123461', 'paybill', 'Retired lately', :'s1', now() - interval '30 days', :'s1', now() - interval '25 hours',
        :'s2', now() - interval '1 day'),
       ('4123462', 'paybill', 'Retired long ago', :'s1', now() - interval '30 days', :'s1', now() - interval '4 days',
        :'s2', now() - interval '3 days');

create function pg_temp.confirm(p_trans text, p_amount integer, p_ref text default '123459',
                                p_time timestamptz default now() - interval '1 minute',
                                p_shortcode text default '4123456') returns void
language plpgsql as $$
declare
    v_in bigint;
begin
    v_in := payments.inbox_append('daraja_billing', '\x7b7d'::bytea);
    perform payments.inbox_mark_parsed(v_in, p_trans, jsonb_build_object('amount_cents', p_amount, 'trans_time', p_time,
        'shortcode', p_shortcode, 'account_ref', p_ref, 'payer_masked', '2547***001'));
end $$;
create function pg_temp.line(p_trans text, p_amount bigint, p_at timestamptz default now() - interval '30 minutes',
                             p_kind text default 'c2b-pay-bill-debit', p_ref text default '123459') returns jsonb
language sql as $$
    select jsonb_build_object('trans_id', p_trans, 'amount_cents', p_amount, 'trx_at', p_at, 'bill_ref', p_ref,
                              'kind', p_kind);
$$;
create function pg_temp.page(p_shortcode text, p_lines jsonb) returns text language sql as $$
    select stored || '/' || seen || '/' || conflicting from billing.statement_record(p_shortcode, p_lines);
$$;
create function pg_temp.state(p_trans text) returns text language sql as $$
    select state || coalesce('/' || verified_by, '') || coalesce('/' || hold_reason, '')
    from billing.receipts where reference = p_trans;
$$;
create function pg_temp.verify(p_as_of timestamptz default now()) returns text language sql as $$
    select verified || '/' || failed || '/' || set_aside from billing.job_verify_receipts(50, p_as_of);
$$;
create function pg_temp.start(p_shortcode text) returns interval language sql as $$
    select now() - w.start_at from billing.pull_window(now()) w where w.shortcode = p_shortcode;
$$;

select pg_temp.confirm('TA1000', 150000);
select pg_temp.confirm('TB1000', 50000, '234564');
select pg_temp.confirm('TM1000', 20000);
select pg_temp.confirm('TS1000', 30000);
select pg_temp.confirm('TC1000', 40000);
select pg_temp.confirm('TK1000', 10000);
select pg_temp.confirm('TK2000', 11000, '123459', now() - interval '49 hours');
select pg_temp.confirm('TN1000', 12000, '123459', now() - interval '49 hours');
select pg_temp.confirm('TV1000', 5000);
select pg_temp.confirm('TR3000', 13000);
select pg_temp.confirm('TL1000', 2000);
select pg_temp.confirm('TP1000', 6000, '123459', now() - interval '3 hours', '4123457');
select payments.job_process_inbox(100);
select billing.job_apply_receipts(50);
select is((select count(*)::integer from billing.receipts where state = 'unverified'), 12,
          'twelve confirmations wait for the statement');

-- what a page must be
select tap.throws_hint($q$select billing.statement_record('4123999', '[]')$q$, 'RD404', 'shortcode_not_found',
                       'an unlisted number is refused');
select tap.throws_hint($q$select billing.statement_record('512345', '[]')$q$, 'RD404', 'shortcode_not_found',
                       'and so is a till');
select tap.throws_hint($q$select billing.statement_record('4123456', null)$q$, 'RD400', 'lines_invalid',
                       'no page is refused');
select tap.throws_hint($q$select billing.statement_record('4123456', '{"lines": []}')$q$, 'RD400', 'lines_invalid',
                       'a page is an array');
select tap.throws_hint(format($q$select billing.statement_record('4123456', %L)$q$,
                              (select jsonb_agg(pg_temp.line('TX' || lpad(g::text, 6, '0'), 100))
                               from generate_series(1, 1001) g)),
                       'RD400', 'lines_invalid', 'of at most 1,000 lines');
select tap.throws_hint(format($q$select billing.statement_record('4123456', %L)$q$, jsonb_build_array(e)),
                       'RD400', 'lines_invalid', d)
from (values ('"TA1"'::jsonb, 'a line is an object'),
             (pg_temp.line('ta1000', 100), 'a TransID is upper case'),
             (pg_temp.line('TA1000', 100) || '{"amount_cents": 1.5}', 'an amount is whole cents'),
             (pg_temp.line('TA1000', 100) || '{"amount_cents": "100"}', 'and a number, not text'),
             (pg_temp.line('TA1000', 100) || '{"amount_cents": -100}', 'and not negative'),
             (pg_temp.line('TA1000', 100) || '{"trx_at": "2026-10-27T10:00:00"}', 'a time carries its offset'),
             (pg_temp.line('TA1000', 100) || '{"trx_at": "2026-13-45T10:00:00Z"}', 'and is a real time'),
             (pg_temp.line('TA1000', 100) || '{"trx_at": "now"}', 'written out'),
             (pg_temp.line('TA1000', 100, now() - interval '8 days'), 'and within 7 days of now'),
             (pg_temp.line('TA1000', 100) || jsonb_build_object('bill_ref', repeat('x', 41)),
              'a bill ref is 40 at most'),
             (pg_temp.line('TA1000', 100, now(), 'C2B-Pay-Bill-Debit'), 'a kind is lower case'),
             (pg_temp.line('TA1000', 100) - 'kind', 'and every field is there')) t(e, d);
select tap.throws_hint(format($q$select billing.statement_record('4123456', %L)$q$,
                              jsonb_build_array(pg_temp.line('TA1000', 150000), pg_temp.line('ta2000', 1))),
                       'RD400', 'lines_invalid', 'one bad line refuses the page');
select is((select count(*)::integer from billing.statement_lines), 0, 'and nothing of it is stored');

-- storing
select is(pg_temp.page('4123456', jsonb_build_array(
              pg_temp.line('TA1000', 150000), pg_temp.line('TB1000', 50000, p_ref => '234564'),
              pg_temp.line('TM1000', 25000), pg_temp.line('TC1000', 40000),
              pg_temp.line('TK1000', 10000, now() - interval '30 minutes', 'reversal'),
              pg_temp.line('TK2000', 11000, now() - interval '49 hours', 'reversal'), pg_temp.line('TV1000', 5000),
              pg_temp.line('TU1000', 7000), pg_temp.line('TR3000', 13000, p_ref => '123450'),
              pg_temp.line('TL1000', 2000, p_ref => ' 123459 '))),
          '10/0/0', 'a page of new lines is stored');
select is(pg_temp.page('4123456', jsonb_build_array(
              pg_temp.line('TA1000', 150000), pg_temp.line('TB1000', 50000, p_ref => '234564'),
              pg_temp.line('TM1000', 25000), pg_temp.line('TC1000', 40000),
              pg_temp.line('TK1000', 10000, now() - interval '30 minutes', 'reversal'),
              pg_temp.line('TK2000', 11000, now() - interval '49 hours', 'reversal'), pg_temp.line('TV1000', 5000),
              pg_temp.line('TU1000', 7000), pg_temp.line('TR3000', 13000, p_ref => '123450'),
              pg_temp.line('TL1000', 2000, p_ref => ' 123459 '))),
          '0/10/0', 'and the same page again stores nothing');
select is(pg_temp.page('4123457', jsonb_build_array(pg_temp.line('TS1000', 30000))), '1/0/0',
          'a line is stored under the paybill it was pulled from');
select is((select string_agg(trans_id, ',' order by trans_id) from billing.statement_lines where payment_id is null),
          'TU1000', 'every line but one has found its payment');
select is(pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TC1000', 41000))), '0/0/1',
          'a line that disagrees is counted');
select is((select amount_cents || '/' || (conflict_at is not null)
           from billing.statement_lines where trans_id = 'TC1000'),
          '40000/true', 'marked, and never overwrites the first');
select is(pg_temp.page('4123457', jsonb_build_array(pg_temp.line('TC1000', 40000))), '0/0/1',
          'nor does the same line from another paybill');
select is(pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TD1000', 1000), pg_temp.line('TD1000', 1000))),
          '1/1/0',
          'a line twice in one page is stored once');
select is(pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TE1000', 1000), pg_temp.line('TE1000', 2000))),
          '1/0/1',
          'and when the copies differ, the first is kept and marked');
select is((select amount_cents || '/' || (conflict_at is not null)
           from billing.statement_lines where trans_id = 'TE1000'),
          '1000/true', 'the first copy is the line');
select is(pg_temp.page('4123456', '[]'), '0/0/0', 'an empty page stores nothing');
select pg_temp.confirm('TU1000', 7000);
select payments.job_process_inbox(100);
select billing.job_apply_receipts(50);
select pg_temp.page('4123456', '[]');
select is((select payment_id from billing.statement_lines where trans_id = 'TU1000'), null,
          'a page without the line leaves it unmatched');
select is(pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TU1000', 7000))), '0/1/0',
          'the next pull shows the line again');
select isnt((select payment_id from billing.statement_lines where trans_id = 'TU1000'), null,
            'and it takes its payment, which has arrived since');
select tap.throws_hint($q$update billing.statement_lines set amount_cents = 1 where trans_id = 'TA1000'$q$,
                       'RD403', 'billing_immutable', 'a stored line keeps its amount');
select tap.throws_hint($q$update billing.statement_lines set conflict_at = now() + interval '1 minute'
                          where trans_id = 'TC1000'$q$,
                       'RD403', 'billing_immutable', 'and its first conflict');
select tap.throws_hint($q$update billing.statement_lines set payment_id = null where trans_id = 'TA1000'$q$,
                       'RD403', 'billing_immutable', 'and its payment');
select tap.throws_hint($q$delete from billing.statement_lines where trans_id = 'TA1000'$q$,
                       'RD403', 'billing_immutable', 'and is never deleted');
select tap.throws_hint($q$truncate billing.statement_lines$q$, 'RD403', 'billing_immutable', 'nor truncated');

-- the window
select tap.throws_hint($q$select * from billing.pull_window(now() + interval '1 minute')$q$, 'RD400', 'as_of_invalid',
                       'a window never ends later than now');
select tap.throws_hint($q$select * from billing.pull_window(null)$q$, 'RD400', 'as_of_invalid', 'nor at no time');
select tap.throws_hint($q$select billing.statement_pulled('4123456', now() + interval '1 minute')$q$,
                       'RD400', 'as_of_invalid', 'a range is never marked pulled past now');
select tap.throws_hint($q$select billing.statement_pulled('4123456', null)$q$, 'RD400', 'as_of_invalid',
                       'nor at no time');
select tap.throws_hint($q$select billing.statement_pulled('512345', now())$q$, 'RD404', 'shortcode_not_found',
                       'nor for a till');
select is(pg_temp.start('4123457'), interval '47 hours 50 minutes',
          'with no mark, 47 h 50 m back, even with a receipt in flight: nothing says what was pulled');
select is(billing.statement_pulled('4123456', now() - interval '30 minutes'), now() - interval '30 minutes',
          'a range stored whole marks its paybill');
select billing.statement_pulled('4123457', now() - interval '20 minutes');
select is((select string_agg(shortcode, ',' order by shortcode) from billing.pull_window(now())),
          '4123456,4123457,4123459,4123461',
          'one range per paybill in force or retired in the last 48 hours, and none for a till');
select is((select count(*)::integer from billing.pull_window(now()) where end_at <> now()), 0, 'each ends at p_as_of');
select is(pg_temp.start('4123456'), interval '47 hours 50 minutes',
          'a receipt older than Pull reaches starts the range 47 h 50 m back, no further');
select is(pg_temp.start('4123457'), interval '3 hours 5 minutes',
          'the oldest in-flight receipt, less 5 minutes, when older than the mark');
select is(pg_temp.start('4123459'), interval '47 hours 50 minutes', 'with nothing pulled or waiting, 47 h 50 m back');
select is(billing.statement_pulled('4123459', now()), now(), 'marked up to now');
select is(billing.statement_pulled('4123459', now() - interval '2 hours'), now(),
          'a run that ends earlier never moves the mark back');
select tap.throws_hint($q$update billing.statement_pulls set through_at = now() - interval '1 day'
                          where shortcode = '4123459'$q$,
                       'RD403', 'billing_immutable', 'nor does anything else');
select tap.throws_hint($q$delete from billing.statement_pulls$q$, 'RD403', 'billing_immutable',
                       'and a mark is never deleted');
select is((select now() - w.start_at from billing.pull_window(now() - interval '1 hour') w
           where w.shortcode = '4123459'),
          interval '1 hour 10 minutes', 'never later than 10 minutes before p_as_of');
update billing.settings set verify_mpesa = false;
select is((select count(*)::integer from billing.pull_window(now())), 0, 'no ranges while verification is off');

-- the verify job
select tap.throws_hint($q$select * from billing.job_verify_receipts(0)$q$, 'RD400', 'limit_invalid', 'a page is 1..50');
select tap.throws_hint($q$select * from billing.job_verify_receipts(51)$q$, 'RD400', 'limit_invalid', 'not 51');
select tap.throws_hint($q$select * from billing.job_verify_receipts(50, now() + interval '1 minute')$q$,
                       'RD400', 'as_of_invalid', 'and never judged later than now');
select is(pg_temp.verify(), '0/0/0', 'nothing is decided while verification is off');
select is(pg_temp.state('TA1000'), 'unverified', 'so a matching line waits');
update billing.settings set verify_mpesa = true;
update payments.payments set state = 'reversed' where trans_id = 'TV1000';
select is(pg_temp.verify(now() - interval '1 day'), '4/4/0', 'on, each line decides its receipt');
select is(pg_temp.state('TA1000'), 'active/pull', 'the same TransID, paybill and amount verify it');
select isnt((select verified_at from billing.receipts where reference = 'TA1000'), null, 'stamped');
select is((select paid_cents from billing.invoices where id = :'ia1'), 100000::bigint, 'and the account settles');
select is(pg_temp.state('TB1000'), 'active/pull', 'each account''s receipts are its own');
select is(pg_temp.state('TM1000'), 'held/unverified_failed', 'another amount holds it');
select is(pg_temp.state('TS1000'), 'held/unverified_failed', 'so does another paybill');
select is(pg_temp.state('TC1000'), 'held/unverified_failed', 'and a line a later pull disagreed with');
select is(pg_temp.state('TR3000'), 'held/unverified_failed',
          'and a line naming another account than the confirmation, since that chose the tenant');
select is(pg_temp.state('TL1000'), 'active/pull', 'the account text is compared trimmed');
select is(pg_temp.state('TK1000'), 'unverified', 'a line that is not a payment decides nothing');
select is(pg_temp.state('TN1000'), 'unverified', 'no line decides nothing within 48 hours of p_as_of');
select is(pg_temp.state('TV1000'), 'unverified', 'a receipt whose payment was reversed is left to the unwind');
select is(pg_temp.verify(), '0/2/0', 'once 48 hours have passed');
select is(pg_temp.state('TN1000'), 'held/unverified_failed', 'a receipt with no line fails');
select is(pg_temp.state('TK2000'), 'held/unverified_failed', 'and so does one whose line is not a payment');
select is((select string_agg((meta ->> 'trans_id') || ':' || (meta ->> 'why'), ',' order by meta ->> 'trans_id')
           from audit.log where what = 'billing.receipt_unverified_failed'),
          'TC1000:conflict,TK2000:not_a_payment,TM1000:mismatch,TN1000:no_line,TR3000:reference,TS1000:mismatch',
          'each failure is audited with why');
select is((select string_agg(reference || ':' || unverified_why, ',' order by reference)
           from billing.receipts where unverified_why is not null),
          'TC1000:conflict,TK2000:not_a_payment,TM1000:mismatch,TN1000:no_line,TR3000:reference,TS1000:mismatch',
          'and keeps it on the receipt, for the staff verification');
select tap.throws_hint($q$update billing.receipts set unverified_why = 'no_line' where reference = 'TR3000'$q$,
                       'RD403', 'billing_immutable', 'the why never changes');
select tap.throws_hint($q$update billing.receipts set unverified_why = 'no_line' where reference = 'TA1000'$q$,
                       'RD403', 'billing_immutable', 'and is written only when Pull fails a receipt');
select tap.throws_hint(format($q$insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at,
                                                               state, hold_reason, recorded_by, unverified_why)
                                 values (%L, 'cash', 'CQ1', 100, now(), 'held', 'unverified_failed', %L,
                                         'no_line')$q$, :'a', :'fin'),
                       'RD403', 'billing_immutable', 'nor on a new receipt');
select throws_ok($q$update billing.receipts set state = 'held', hold_reason = 'unverified_failed'
                    where reference = 'TV1000'$q$, '23514',
                 'new row for relation "receipts" violates check constraint "receipts_failed_why"',
                 'an unverified_failed hold always says why');
select is((select string_agg((meta ->> 'trans_id') || '/' || (meta ->> 'severity'), ',')
           from audit.log where what = 'security.alert' and meta ->> 'rule' = 'payment_reference_mismatch'),
          'TR3000/high', 'only the line naming another account raises the security alert');
select is(pg_temp.verify(), '0/0/0', 'a second pass decides nothing');
select is(pg_temp.start('4123456'), interval '40 minutes',
          'the mark, less 10 minutes, when older than every in-flight receipt');
select pg_temp.confirm('TW2000', 3000, 'acc  123459');
select payments.job_process_inbox(100);
select billing.job_apply_receipts(50);
select id as tw_id, version as tw_v from billing.receipts where reference = 'TW2000' \gset
select billing.receipt_assign(:'fin', :'tw_id', :'a', :tw_v);
select pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TW2000', 3000, p_ref => 'ACC 123459')));
select is(pg_temp.verify(), '1/0/0',
          'account text compares as the adapter writes it: one space for a run, any case');
select pg_temp.confirm('TX1000', 9000, '234564');
select pg_temp.confirm('TY1000', 8000);
select payments.job_process_inbox(100);
select billing.job_apply_receipts(50);
select pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TX1000', 9000, p_ref => '234564'),
                                                pg_temp.line('TY1000', 8000)));
create function pg_temp.fault() returns trigger language plpgsql as $$
begin
    if new.reference = 'TX1000' and new.state = 'active' then
        raise exception 'test fault' using errcode = 'RD409', hint = 'test_fault';
    end if;
    return new;
end $$;
create trigger receipts_test_fault before update on billing.receipts for each row execute function pg_temp.fault();
select is(pg_temp.verify(), '1/0/1', 'an account that fails is set aside alone');
select is((select job || '/' || sqlstate || '/' || hint from billing.account_errors where tenant_id = :'b'),
          'verify/RD409/test_fault', 'with its code and hint');
select is(pg_temp.state('TX1000'), 'unverified', 'and nothing of it changed');
select is(pg_temp.verify(), '0/0/0', 'it waits for its retry');
drop trigger receipts_test_fault on billing.receipts;
update billing.account_errors
set first_at = now() - interval '2 hours', last_at = now() - interval '2 hours', retry_at = now() - interval '1 hour';
select is(pg_temp.verify(), '1/0/0', 'and is decided by its line when it comes round');
select is((select count(*)::integer from billing.account_errors), 0, 'its row goes');
select pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TJ1000', 4000), pg_temp.line('TJ2000', 4100)));
select billing.collection_record(:'fin', '4123456', 'TJ1000', 4000, now() - interval '30 minutes', '123459',
                                 'portal statement, TJ1000');
select billing.collection_record(:'fin', '4123456', 'TJ2000', 4100, now() - interval '30 minutes', '234564',
                                 'portal statement, TJ2000');
select is((select string_agg(trans_id, ',' order by trans_id) from billing.statement_lines
           where trans_id like 'TJ%' and payment_id is null),
          'TJ1000,TJ2000', 'a line pulled before its payment was recorded has no payment');
select is(pg_temp.verify(), '1/1/0', 'staff entries below the bound are decided by the statement too');
select is(pg_temp.state('TJ1000'), 'active/pull', 'one the statement shows is verified');
select is((select string_agg(sl.trans_id, ',' order by sl.trans_id)
           from billing.statement_lines sl join payments.payments p on p.id = sl.payment_id
           where sl.trans_id like 'TJ%' and p.trans_id = sl.trans_id),
          'TJ1000,TJ2000', 'and each line that decided a receipt takes its payment');
select is(pg_temp.state('TJ2000') || '/' || (select unverified_why from billing.receipts where reference = 'TJ2000'),
          'held/unverified_failed/reference', 'a staff entry naming another account than the statement fails');
select is((select string_agg((meta ->> 'trans_id') || ':' || (meta ->> 'rule'), ',' order by meta ->> 'trans_id')
           from audit.log
           where what = 'security.alert'
             and meta ->> 'rule' in ('payment_reference_mismatch', 'collection_reference_mismatch')),
          'TJ2000:collection_reference_mismatch,TR3000:payment_reference_mismatch',
          'and raises its own alert, while a confirmation raises only the old one');
select is((select (meta ->> 'severity') || '/' || ((meta ->> 'recorded_by') = :'fin')::text
           from audit.log where what = 'security.alert' and meta ->> 'rule' = 'collection_reference_mismatch'),
          'medium/true', 'medium, naming who recorded it');
select is((select string_agg(k, ',' order by k)
           from audit.log l, jsonb_object_keys(l.meta) k
           where l.what = 'security.alert' and l.meta ->> 'rule' = 'collection_reference_mismatch'),
          'event_id,receipt,recorded_by,rule,severity,shortcode,subject,trans_id', 'and never the payer''s text');
select throws_ok($q$insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day,
                                                  account_ref, state)
                    values ('TJ3000', 'manual', 4200, now(), core.operating_day(now()), '123459', 'collection')$q$,
                 '23514',
                 'new row for relation "payments" violates check constraint "payments_collection_has_shortcode"',
                 'a collection always names its paybill, which Pull compares');

-- the checks
insert into billing.statement_lines(trans_id, shortcode, amount_cents, trx_at, bill_ref, kind, pulled_at)
values ('TU2000', '4123456', 100, now() - interval '3 hours', '', 'c2b-pay-bill-debit', now() - interval '2 hours'),
       ('TU3000', '4123456', 100, now() - interval '3 hours', '', 'reversal', now() - interval '2 hours'),
       ('TU4000', '4123456', 100, now() - interval '3 hours', '', 'c2b-pay-bill-debit', now() - interval '2 hours'),
       ('TU5000', '4123456', 100, now() - interval '30 minutes', '', 'c2b-pay-bill-debit',
        now() - interval '30 minutes');
select pg_temp.confirm('TU4000', 100);
select payments.job_process_inbox(100);
select is((select failing from billing.job_invariants() where check_name = 'statement_unmatched_1h'), 1,
          'a paying line with no payment an hour after it was pulled is counted, unmarked ones checked again');
select is((select failing from billing.job_invariants() where check_name = 'statement_conflict'), 2,
          'each line a later pull disagreed with is counted');
insert into billing.statement_lines(trans_id, shortcode, amount_cents, trx_at, bill_ref, kind, pulled_at)
values ('TU6000', '4123456', 60000000, now() - interval '3 hours', '123459', 'c2b-pay-bill-debit',
        now() - interval '2 hours');
select is((select failing from billing.job_invariants() where check_name = 'statement_unmatched_1h'), 2,
          'a line above the adapter''s ceiling, whose confirmation the adapter refused, is counted');
select isnt((select approval_id from billing.collection_record(:'fin', '4123456', 'TU6000', 60000000,
                                                              now() - interval '3 hours', '123459',
                                                              'portal statement, TU6000')),
            null, 'staff record it from the statement, and a second person checks it');
select is((select failing from billing.job_invariants() where check_name = 'statement_unmatched_1h'), 1,
          'and its line no longer counts');

-- the staff read
select billing.day_of(trx_at) as d0 from billing.statement_lines where trans_id = 'TA1000' \gset
insert into billing.statement_lines(trans_id, shortcode, amount_cents, trx_at, bill_ref, kind)
select 'TZ9000', '4123456', 700, trx_at, 'ab' || chr(8238) || 'c', 'c2b-pay-bill-debit'
from billing.statement_lines where trans_id = 'TA1000';
select tap.mk_user('owner_user') as own \gset
select tap.throws_hint(format($q$select * from billing.statement_lines_for_day(%L, %L)$q$, :'own', :'d0'),
                       'RD403', 'not_staff', 'a member cannot read the statement');
select tap.throws_hint(format($q$select * from billing.statement_lines_for_day(%L, %L)$q$, :'fin',
                              billing.day_of(now()) + 1),
                       'RD400', 'day_invalid', 'nor a day not yet begun');
select tap.throws_hint(format($q$select * from billing.statement_lines_for_day(%L, %L, null, 0)$q$, :'fin', :'d0'),
                       'RD400', 'limit_invalid', 'a page is 1..500');
select results_eq(format($q$select trans_id, amount_cents, pays, payment_id
                            from billing.statement_lines_for_day(%L, %L)$q$, :'fin', :'d0'),
                  format($q$select trans_id, amount_cents, billing.statement_pays(kind), payment_id
                            from billing.statement_lines where billing.day_of(trx_at) = %L order by trans_id$q$, :'d0'),
                  'the day''s lines in TransID order, each with whether it pays and its payment');
select is((select string_agg(trans_id, ',') from billing.statement_lines_for_day(:'fin', :'d0', 'TA1000', 2)),
          (select string_agg(trans_id, ',' order by trans_id)
           from (select sl.trans_id from billing.statement_lines sl
                 where billing.day_of(sl.trx_at) = :'d0' and sl.trans_id > 'TA1000'
                 order by sl.trans_id limit 2) x),
          'a page after a TransID');
select is((select bill_ref from billing.statement_lines_for_day(:'fin', :'d0') where trans_id = 'TZ9000'),
          'ab<U+202E>c', 'the payer''s text arrives neutralised');

-- the staff set-aside read and clear know the verify job's rows
insert into billing.account_errors(tenant_id, job, sqlstate, hint, retry_at)
values (:'a', 'verify', 'RD409', 'test_fault', now() + interval '1 hour'),
       (:'b', 'issue', 'RD400', 'lines_invalid', now() + interval '1 hour'),
       (:'b', 'verify', 'RD409', 'test_fault', now() + interval '1 hour');
select min(ref) as v_first, max(ref) as v_last from billing.set_aside_list(:'fin') where kind = 'account_verify' \gset
select is((select string_agg(kind, ',') from billing.set_aside_list(:'fin') where kind like 'account_%'),
          'account_issue,account_verify,account_verify',
          'set_aside_list shows the verify job''s rows as account_verify');
select is((select string_agg(kind || ':' || ref, ',') from billing.set_aside_list(:'fin', 'account_issue', :'b', 1)),
          'account_verify:' || :'v_first', 'a page crosses into them');
select is((select string_agg(kind || ':' || ref, ',')
           from billing.set_aside_list(:'fin', 'account_verify', :'v_first', 1)),
          'account_verify:' || :'v_last', 'and continues past one');
select is((select count(*)::integer from billing.set_aside_list(:'fin', 'account_verify', :'v_last')
           where kind like 'account_%'), 0, 'to the end of the accounts');
select tap.throws_hint(format('select * from billing.set_aside_list(%L, %L, %L)', :'fin', 'account_audit', :'a'),
                       'RD400', 'filter_invalid', 'a kind no job makes is still refused');
select lives_ok(format('select billing.set_aside_clear(%L, %L, %L)', :'fin', 'account_verify', :'b'),
                'set_aside_clear takes the verify job''s kind');
select is((select string_agg(job, ',' order by job) from billing.account_errors where tenant_id = :'b'), null,
          'and the account''s rows go together');
select is((select string_agg(c ->> 'job', ',' order by c ->> 'job')
           from audit.log l cross join jsonb_array_elements(l.meta -> 'cleared') c
           where l.what = 'billing.set_aside_clear' and l.meta ->> 'kind' = 'account_verify'),
          'issue,verify', 'audited with every row it cleared');
select tap.throws_hint(format('select billing.set_aside_clear(%L, %L, %L)', :'fin', 'account_audit', :'a'), 'RD400',
                       'kind_invalid', 'and an unknown kind is still refused');
select billing.set_aside_clear(:'fin', 'account_verify', :'a');
select is((select count(*)::integer from billing.account_errors), 0, 'the other account clears by its own row');

-- verify_attacks.sql follows, with the staff verification's cases, and ends the plan.
-- Security's attack cases on the staff verification of a receipt Pull failed (README choice 10, review sections 22
-- and 27), with db's floor cases: billing.receipt_verify(p_actor, p_receipt, p_reason, p_version) asks, returning
-- (id, approval_id), and billing.approval_decide's second person applies it through billing.receipt_verify_apply,
-- making the receipt active with verified_by 'staff'.
-- Runs after check_pull.sql in the same session, on its fixtures (TN1000 no_line, TR3000 reference with a line naming
-- no account, TM1000 mismatch, TC1000 conflict, TK2000 not_a_payment, TA1000 verified), and ends the plan.
-- rada_api reads no receipt, so each request is built as the owner first and run under the role.

create function pg_temp.ask_sql(p_actor uuid, p_ref text, p_reason text default 'Portal statement ref QX1234ABCD',
                                p_bump integer default 0) returns text language sql as $$
    select format('select * from billing.receipt_verify(%L, %L, %L, %s)', p_actor, r.id, p_reason, r.version + p_bump)
    from billing.receipts r where r.reference = p_ref
$$;

select tap.staff_trust(tap.mk_user('staff', 'finance')) as fin2 \gset
select tap.mk_user('staff', 'finance') as fresh \gset

-- TQ1000 arrives 8 days after its TransTime and is held time_out_of_bound. TR4000 and TR5000 were confirmed to B, but
-- the statement's text names A. TN2000 to TN6000 are no_line receipts.
select pg_temp.confirm('TQ1000', 9000, '123459', now() - interval '8 days');
select pg_temp.confirm('TR4000', 14000, '234564');
select pg_temp.confirm('TR5000', 15000, '234564');
select pg_temp.confirm('TN2000', 8000, '123459', now() - interval '49 hours');
select pg_temp.confirm('TN3000', 8100, '123459', now() - interval '49 hours');
select pg_temp.confirm('TN4000', 8200, '123459', now() - interval '49 hours');
select pg_temp.confirm('TN5000', 8300, '123459', now() - interval '49 hours');
select pg_temp.confirm('TN6000', 8400, '123459', now() - interval '49 hours');
select payments.job_process_inbox(100);
select billing.job_apply_receipts(50);
select pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TR4000', 14000, p_ref => '123459'),
                                                 pg_temp.line('TR5000', 15000, p_ref => '123459')));
select pg_temp.verify();

-- 1 to 3: only the move from unverified writes the why, so a time_out_of_bound hold never reaches staff verification
-- without the statement being read first (condition 2).
select is(pg_temp.state('TQ1000'), 'held/time_out_of_bound', 'TQ1000 is held time_out_of_bound');
select tap.throws_hint($q$update billing.receipts set hold_reason = 'unverified_failed', unverified_why = 'no_line'
                          where reference = 'TQ1000'$q$,
                       'RD403', 'billing_immutable',
                       'a time_out_of_bound hold cannot be switched to unverified_failed with a why');
select throws_ok($q$update billing.receipts set hold_reason = 'unverified_failed' where reference = 'TQ1000'$q$,
                 '23514', null, 'nor without one');

-- 4 to 6: the setup the rest stands on.
select is(pg_temp.state('TR4000'), 'held/unverified_failed', 'TR4000 is held, its statement naming A');
select is((select unverified_why from billing.receipts where reference = 'TR4000'), 'reference', 'why reference');
select is(pg_temp.state('TN2000'), 'held/unverified_failed', 'TN2000 is held, no line in 48 hours');

-- 7 to 8: who may call it.
select ok(has_function_privilege('rada_api', 'billing.receipt_verify(uuid,uuid,text,integer)', 'execute')
          and not has_function_privilege('rada_worker', 'billing.receipt_verify(uuid,uuid,text,integer)', 'execute'),
          'receipt_verify is rada_api''s alone');
select ok(not exists (select 1 from pg_proc p, unnest(p.proargnames) n
                      where p.oid = 'billing.receipt_verify(uuid,uuid,text,integer)'::regprocedure
                        and n like '%tenant%'),
          'staff never name the tenant: a reference receipt goes where the statement says');

-- 9 to 15: what may be asked. Only no_line and reference, and a reference only when the statement names an account.
select pg_temp.ask_sql(:'fin', 'TM1000') as q_tm, pg_temp.ask_sql(:'fin', 'TC1000') as q_tc,
       pg_temp.ask_sql(:'fin', 'TK2000') as q_tk, pg_temp.ask_sql(:'fin', 'TA1000') as q_ta,
       pg_temp.ask_sql(:'fin', 'TQ1000') as q_tq, pg_temp.ask_sql(:'fin', 'TR3000') as q_tr3,
       pg_temp.ask_sql(:'fresh', 'TR4000') as q_fresh, pg_temp.ask_sql(:'fin', 'TN1000', '') as q_empty,
       pg_temp.ask_sql(:'fin', 'TN1000', 'Portal ' || chr(8238) || 'ref') as q_bidi,
       pg_temp.ask_sql(:'fin', 'TN1000', repeat('x', 201)) as q_long,
       pg_temp.ask_sql(:'fin', 'TN1000', p_bump => 1) as q_stale \gset
set local role rada_api;
select tap.throws_hint(:'q_tm', 'RD409', 'receipt_state', 'a mismatch is never staff-verified');
select tap.throws_hint(:'q_tc', 'RD409', 'receipt_state', 'a conflict is never staff-verified');
select tap.throws_hint(:'q_tk', 'RD409', 'receipt_state', 'a line that is not a payment is never staff-verified');
select tap.throws_hint(:'q_ta', 'RD409', 'receipt_state', 'a receipt Pull verified is not held');
select tap.throws_hint(:'q_tq', 'RD409', 'receipt_state',
                       'a time_out_of_bound hold goes through finance''s assign and Pull first');
select tap.throws_hint(:'q_tr3', 'RD409', 'receipt_state',
                       'a reference whose statement text names no account stays held');
select tap.throws_hint(:'q_fresh', 'RD403', 'staff_untrusted',
                       'an account in its first 72 hours cannot ask (SEC-42, section 24)');

-- 16 to 19: the reason names the evidence, and the version is current.
select tap.throws_hint(:'q_empty', 'RD400', 'reason_invalid', 'an empty reason is refused');
select tap.throws_hint(:'q_bidi', 'RD400', 'reason_invalid', 'a reason with a bidi control is refused (text_ok)');
select tap.throws_hint(:'q_long', 'RD400', 'reason_invalid', 'an over-long reason is refused');
select tap.throws_hint(:'q_stale', 'RD409', 'version_conflict', 'a stale version is refused');
reset role;

-- 20 to 27: always a second person, never the asker, the setup account or a fresh account.
select id as tn1, version as tn1_v from billing.receipts where reference = 'TN1000' \gset
select identity.bootstrap_actor() as boot \gset
select tap.mk_invoice(:'a', 10000000) as ia_big \gset
set local role rada_api;
select approval_id as vn_id
from billing.receipt_verify(:'fin', :'tn1', 'Portal statement ref QX1234ABCD', :tn1_v) \gset
reset role;
select is((select state from billing.approvals where id = :'vn_id'), 'pending',
          'a 120-shilling verification still waits for a second person (condition 1)');
select is(pg_temp.state('TN1000'), 'held/unverified_failed', 'and the receipt stays held meanwhile');
set local role rada_api;
select tap.throws_hint(format('select billing.approval_decide(%L, %L, true, %L, 1)', :'fin', :'vn_id', 'ok'),
                       'RD403', 'same_approver', 'the asker never approves');
select tap.throws_hint(format('select billing.approval_decide(%L, %L, true, %L, 1)', :'boot', :'vn_id', 'ok'),
                       'RD403', 'permission_denied', 'the setup account never approves');
select tap.throws_hint(format('select billing.approval_decide(%L, %L, true, %L, 1)', :'fresh', :'vn_id', 'ok'),
                       'RD403', 'staff_untrusted', 'an account in its first 72 hours never approves (SEC-42)');
select (billing.approval_decide(:'fin2', :'vn_id', true, 'Seen on the portal statement', 1)).state as vn_after \gset
reset role;
select is(:'vn_after'::text, 'applied', 'a second, trusted finance member applies it');
select is(pg_temp.state('TN1000'), 'active/staff', 'the receipt is active, verified by staff');
select ok(exists (select 1 from billing.allocations l where l.receipt_id = :'tn1' and l.invoice_id = :'ia_big'),
          'and its money is applied to the tenant''s open invoice');

-- 28: the why stays as history.
select is((select unverified_why from billing.receipts where reference = 'TN1000'), 'no_line',
          'the receipt keeps why Pull failed it after it leaves the hold');

-- 29 to 31: a reference receipt moves to the tenant the statement names, chosen by the procedure in _apply.
select id as tr4, version as tr4_v from billing.receipts where reference = 'TR4000' \gset
set local role rada_api;
select approval_id as vr_id
from billing.receipt_verify(:'fin', :'tr4', 'Portal statement ref QX1234ABCD', :tr4_v) \gset
select billing.approval_decide(:'s2', :'vr_id', true, 'Statement names A', 1);
reset role;
select is(pg_temp.state('TR4000'), 'active/staff', 'the reference receipt is verified');
select is((select tenant_id from billing.receipts where reference = 'TR4000'), :'a'::uuid,
          'to A, whose account the statement names, not B, whom the callback named');
select ok(not exists (select 1 from billing.allocations l join billing.invoices i on i.id = l.invoice_id
                      where l.receipt_id = :'tr4' and i.tenant_id = :'b'),
          'nothing of it reaches B');

-- 32 to 34: _apply re-checks. One request per receipt, and a payment reversed meanwhile makes the request stale.
select id as tn2, version as tn2_v from billing.receipts where reference = 'TN2000' \gset
set local role rada_api;
select approval_id as vs_id
from billing.receipt_verify(:'fin', :'tn2', 'Portal statement ref QX1234ABCD', :tn2_v) \gset
select tap.throws_hint(format('select * from billing.refund_record(%L, %L, 1000, %L)', :'fin2', :'tn2', 'QX9999ZZZZ'),
                       'RD409', 'approval_state', 'no other movement while the verification waits');
reset role;
select payments.mark_reversed(:'s1', (select payment_id from billing.receipts where reference = 'TN2000'),
                              'Reversed by Safaricom');
set local role rada_api;
select (billing.approval_decide(:'s2', :'vs_id', true, 'Seen on the portal', 1)).state as vs_after \gset
reset role;
select is(:'vs_after'::text, 'stale', 'a payment reversed after the ask makes the approval stale, not applied');
select isnt(pg_temp.state('TN2000'), 'active/staff', 'and the receipt is never verified');

-- 35 to 37: V1 (a). Pull never reads a held receipt again, so a line stored after a no_line hold is evidence staff
-- never override: the request goes stale, and the receipt leaves only by refund.
select id as tn3, version as tn3_v from billing.receipts where reference = 'TN3000' \gset
set local role rada_api;
select approval_id as v1a_id
from billing.receipt_verify(:'fin', :'tn3', 'Portal statement ref QX1234ABCD', :tn3_v) \gset
reset role;
select pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TN3000', 8100, now() - interval '49 hours')));
set local role rada_api;
select (billing.approval_decide(:'s2', :'v1a_id', true, 'Seen on the portal', 1)).state as v1a_after \gset
reset role;
select is(:'v1a_after'::text, 'stale', 'V1: a line stored for a no_line receipt after the ask makes it stale');
select is(pg_temp.state('TN3000'), 'held/unverified_failed', 'and the receipt stays held');
select pg_temp.ask_sql(:'fin', 'TN3000') as q_v1a \gset
set local role rada_api;
select tap.throws_hint(:'q_v1a', 'RD409', 'receipt_state', 'V1: nor can it be asked again');
reset role;

-- 38 to 40: V1 (b). A later pull that disagrees with a reference receipt's line makes that line no evidence.
select id as tr5, version as tr5_v from billing.receipts where reference = 'TR5000' \gset
set local role rada_api;
select approval_id as v1b_id
from billing.receipt_verify(:'fin', :'tr5', 'Portal statement ref QX1234ABCD', :tr5_v) \gset
reset role;
select pg_temp.page('4123456', jsonb_build_array(pg_temp.line('TR5000', 15001, p_ref => '123459')));
set local role rada_api;
select (billing.approval_decide(:'s2', :'v1b_id', true, 'Statement names A', 1)).state as v1b_after \gset
reset role;
select is(:'v1b_after'::text, 'stale', 'V1: a conflict on a reference receipt''s line after the ask makes it stale');
select is(pg_temp.state('TR5000'), 'held/unverified_failed', 'and the receipt stays held');
select pg_temp.ask_sql(:'fin', 'TR5000') as q_v1b \gset
set local role rada_api;
select tap.throws_hint(:'q_v1b', 'RD409', 'receipt_state', 'V1: nor can it be asked again');
reset role;

-- 41 to 42: the trail. The asked and the applied verification are audited, never with the payer's text.
select ok(exists (select 1 from audit.log l where l.what = 'billing.receipt_verify_asked'
                    and l.meta ->> 'approval' = :'vr_id' and l.meta ->> 'to' = :'a' and l.meta ->> 'from' = :'b'),
          'the ask is audited with the tenant it was paid to and the one the statement names');
select is((select string_agg(l.what || ':' || (select string_agg(k, ',' order by k) from jsonb_object_keys(l.meta) k),
                              ' ' order by l.what)
           from audit.log l
           where l.what in ('billing.receipt_verify_asked', 'billing.receipt_staff_verified')
             and l.meta ->> 'receipt' = :'tn1'),
          'billing.receipt_staff_verified:approval,from,receipt,why '
          'billing.receipt_verify_asked:amount_cents,approval,from,reason,receipt,to,why',
          'the ask and the verification are audited with these keys only, never the account text');

-- 43: a receipt held for another reason is never staff-verified, even with a why kept from an earlier hold.
update billing.receipts set hold_reason = 'staff_hold' where reference = 'TN6000';
select pg_temp.ask_sql(:'fin', 'TN6000') as q_other \gset
set local role rada_api;
select tap.throws_hint(:'q_other', 'RD409', 'receipt_state', 'a staff hold is not Pull''s, whatever why it keeps');
reset role;

-- 44: the table refuses a staff verification of a receipt the statement contradicted.
select throws_ok($q$update billing.receipts set state = 'active', hold_reason = null, verified_by = 'staff',
                        verified_at = now() where reference = 'TM1000'$q$,
                 '23514', null, 'a mismatch can never be marked verified by staff, whatever writes it');

-- 45 to 48: the floor (db's (10) steps 1, 3 and 4). It is fixed with the action, no rule lowers it, and a request
-- that cannot reach it is refused.
select tap.throws_hint($q$update billing.approval_actions set min_needed = 0 where key = 'receipt_verify'$q$,
                       'RD403', 'billing_immutable', 'an action keeps its floor');
set local role rada_api;
select tap.throws_hint(format($q$select * from billing.approval_rule_set(%L, 'receipt_verify', 0, 250000,
                                                                        interval '1 day', 'Lower it', 1)$q$, :'s1'),
                       'RD400', 'rule_invalid', 'no rule goes below the floor');
reset role;
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by)
values ('receipt_verify', true, now(), 0, 0, interval '0', :'s1');
select id as tn5, version as tn5_v from billing.receipts where reference = 'TN5000' \gset
set local role rada_api;
select approval_id as vf_id
from billing.receipt_verify(:'fin', :'tn5', 'Portal statement ref QX1234ABCD', :tn5_v) \gset
reset role;
select is((select (a.state, a.needed)::text from billing.approvals a where a.id = :'vf_id'), '(pending,1)',
          'a rule of 0 written past the guard still leaves the request waiting for one more person');
select set_config('app.bypass_rls', 'on', true);
update identity.users set status = 'disabled' where kind = 'staff' and id <> :'fin';
select pg_temp.ask_sql(:'fin', 'TN4000') as q_alone \gset
set local role rada_api;
select tap.throws_hint(:'q_alone', 'RD409', 'approvers_unavailable',
                       'with nobody else able to decide, the request is refused, never applied alone');
reset role;

select * from finish();
