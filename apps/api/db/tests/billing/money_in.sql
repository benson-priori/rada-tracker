-- The money-in block (spec sections 4, 5 and 7.1) on db's real tables and approval engine, for
-- db/tests/billing/money_in.sql. Invoices come from tap.mk_invoice, and every request ends through
-- billing.approval_decide or billing.approval_withdraw. A lower receipt_record bound, where a case needs one, is
-- a rule row from now, as a staff change would write it.
set constraints all immediate;
select plan(132);

select tap.mk_user('staff', 'super') as s1 \gset
select tap.staff_trust(:'s1');
select tap.mk_user('staff', 'finance') as fin \gset
select tap.staff_trust(:'fin');
select tap.mk_user('staff', 'finance') as fin2 \gset
select tap.staff_trust(:'fin2');
select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_tenant('C') as c \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
insert into billing.accounts(tenant_id, account_no, next_starts_on)
values (:'a', '123459', '2026-09-01'), (:'b', '234564', '2026-10-01');
select tap.mk_invoice(:'a', 100000) as ia1 \gset
select tap.mk_invoice(:'a', 100000) as ia2 \gset
select tap.mk_invoice(:'b', 50000) as ib1 \gset
select core.collection_shortcode_add(:'s1', '4123456', 'paybill', 'Main');
create function pg_temp.confirm(p_source text, p_trans text, p_amount integer, p_ref text,
                                p_time timestamptz default now() - interval '1 minute') returns void
language plpgsql as $$
declare
    v_in bigint;
begin
    v_in := payments.inbox_append(p_source, '\x7b7d'::bytea);
    perform payments.inbox_mark_parsed(v_in, p_trans, jsonb_build_object('amount_cents', p_amount, 'trans_time', p_time,
        'shortcode', '4123456', 'account_ref', p_ref, 'payer_masked', '2547***001'));
end $$;

create function pg_temp.decide(p_actor uuid, p_approval uuid, p_approve boolean) returns text language plpgsql as $$
begin
    return (select d.state || coalesce('/' || d.stale_reason, '')
            from billing.approval_decide(p_actor, p_approval, p_approve, 'checked',
                                         (select a.version from billing.approvals a where a.id = p_approval)) d);
end $$;
create function pg_temp.withdraw(p_actor uuid, p_approval uuid) returns text language plpgsql as $$
begin
    return (billing.approval_withdraw(p_actor, p_approval, 'not needed',
                                      (select a.version from billing.approvals a where a.id = p_approval))).state;
end $$;

-- the display of payer-typed text
select is(core.display_text('ab' || chr(8238) || 'c'), 'ab<U+202E>c', 'a bidi override is shown as its code');
select is(core.display_text('KDA 123'), 'KDA 123', 'plain text is unchanged');
select is(core.display_text('a' || chr(173) || 'b' || chr(917569)), 'a<U+00AD>b<U+E0041>',
          'a soft hyphen and a tag character are shown as their codes, in five digits when they need them');

-- intake
select pg_temp.confirm('daraja_billing', 'TA1', 150000, ' 123459 ');
select pg_temp.confirm('daraja_c2b', 'TW1', 300000, '123459');
select pg_temp.confirm('daraja_billing', 'TR1', 20000, '123450');
select pg_temp.confirm('daraja_billing', 'TR2', 7000, chr(8238) || '123459');
select pg_temp.confirm('daraja_billing', 'TT1', 300000, '123459', now() - interval '10 days');
select is((select collected from payments.job_process_inbox(100)), 5, 'five collections from the inbox');
select tap.throws_hint($q$select billing.job_apply_receipts(0)$q$, 'RD400', 'limit_invalid', 'a page is 1..50');
select is((select receipted from billing.job_apply_receipts(50)), 5, 'each becomes a receipt');
select is((select receipted + unwound + set_aside from billing.job_apply_receipts(50)), 0,
          'and a second pass makes none');
select is((select count(*)::integer from payments.payments p join billing.receipts r on r.payment_id = p.id
           where p.receipted_at = r.received_at), 5, 'each payment is marked receipted, at its receipt''s time');
update payments.payments set receipted_at = null where trans_id = 'TR1';
select is((select receipted + unwound + set_aside from billing.job_apply_receipts(50)), 0,
          'a payment whose mark was lost makes no second receipt');
select isnt((select receipted_at from payments.payments where trans_id = 'TR1'), null,
            'and is marked again from its receipt');
select throws_ok($q$update payments.payments set unwound_at = now() where trans_id = 'TA1'$q$, '23514',
                 'new row for relation "payments" violates check constraint "payments_unwound_receipted"',
                 'only a reversed payment with a receipt is marked unwound');
select is((select state || '/' || tenant_id::text from billing.receipts where reference = 'TA1'), 'unverified/' || :'a',
          'the billing door with a good account number is the tenant''s, unverified');
select is((select paid_cents from billing.invoices where id = :'ia1'), 0::bigint, 'and pays nothing until verified');
select is((select hold_reason from billing.receipts where reference = 'TW1'), 'wrong_door',
          'the fare door to Rada''s number is held');
select is((select hold_reason || '/' || coalesce(tenant_id::text, '-') from billing.receipts where reference = 'TR1'),
          'reference_invalid/-', 'a wrong check digit names nobody');
select is((select hold_reason from billing.receipts where reference = 'TR2'), 'reference_invalid',
          'nothing is stripped from the account text to make a number');
select is((select hold_reason from billing.receipts where reference = 'TT1'), 'time_out_of_bound',
          'a time far from arrival is held');
update billing.settings set verify_mpesa = false;
select pg_temp.confirm('daraja_billing', 'TA2', 50000, '123459');
select payments.job_process_inbox(100);
select billing.job_apply_receipts(50);
select is((select state || '/' || verified_by from billing.receipts where reference = 'TA2'), 'active/off',
          'with verification off it is active at once');
select is((select paid_cents from billing.invoices where id = :'ia1'), 50000::bigint, 'and pays the oldest invoice');
select is((select count(*)::integer from billing.allocations where reason = 'settle'), 1, 'through one allocation');

-- the held list
select is((select count(*)::integer from billing.receipts_held_list(:'fin')), 4, 'finance sees the four held receipts');
select is((select account_ref from billing.receipts_held_list(:'fin') where reference = 'TR2'), '<U+202E>123459',
          'with the payer''s text neutralised');
select is((select account_ref from billing.receipts where reference = 'TR2'), chr(8238) || '123459',
          'while the row keeps it raw');
select tap.throws_hint(format($q$select * from billing.receipts_held_list(%L)$q$, :'owner_a'), 'RD403', 'not_staff',
                       'a member cannot list them');
select received_at as p_at, id as p_id from billing.receipts_held_list(:'fin', null, null, 2)
order by received_at desc, id desc limit 1 \gset
select is((select count(*)::integer from billing.receipts_held_list(:'fin', :'p_at', :'p_id')), 2,
          'the page after two has the other two');

-- assignment
select id as tr1_id, version as tr1_version from billing.receipts where reference = 'TR1' \gset
select tap.throws_hint(format($q$select * from billing.receipt_assign(%L, %L, %L, %s)$q$, :'fin', :'tr1_id', :'a',
                              :tr1_version + 1), 'RD409', 'version_conflict', 'a stale version is refused');
select tap.throws_hint(format($q$select * from billing.receipt_assign(%L, %L, %L, %s)$q$, :'fin', :'tr1_id', :'c',
                              :tr1_version), 'RD404', 'account_not_found', 'a tenant with no account takes no money');
select is((select id from billing.receipt_assign(:'fin', :'tr1_id', :'a', :tr1_version)), :'tr1_id'::uuid,
          'a held receipt is assigned at once below the bound');
select is((select state || '/' || verified_by from billing.receipts where id = :'tr1_id'), 'active/off',
          'active while verification is off');
select is((select paid_cents from billing.invoices where id = :'ia1'), 70000::bigint, 'and it settles');
select is((select count(*)::integer from audit.log where what = 'billing.receipt_assigned'), 1, 'audited');
update billing.receipts set state = 'held', hold_reason = 'unverified_failed', unverified_why = 'no_line'
where reference = 'TA1';
select tap.throws_hint(format($q$select * from billing.receipt_assign(%L, (select id from billing.receipts
                              where reference = 'TA1'), %L, null)$q$, :'fin', :'a'), 'RD409', 'receipt_state',
                       'a receipt Pull showed false is never assigned');
select id as tw1 from billing.receipts where reference = 'TW1' \gset
select approval_id as ap1 from billing.receipt_assign(:'fin', :'tw1', :'a', null) \gset
select is((select state from billing.receipts where id = :'tw1'), 'held', 'above the bound it waits, still held');
select tap.throws_hint(format($q$select * from billing.refund_record(%L, %L, 1000, 'RFW1')$q$, :'fin', :'tw1'),
                       'RD409', 'approval_state', 'and nothing else is asked of it meanwhile');
select is(pg_temp.decide(:'s1', :'ap1', true), 'applied', 'approved, it applies');
select is((select state || '/' || tenant_id::text from billing.receipts where id = :'tw1'), 'active/' || :'a',
          'and the receipt is the tenant''s');
select is((select string_agg(status, ',' order by boundary_on) from billing.invoices where tenant_id = :'a'),
          'paid,paid', 'paying both its invoices');
select id as tt1 from billing.receipts where reference = 'TT1' \gset
select approval_id as ap2 from billing.receipt_assign(:'fin', :'tt1', :'b', null) \gset
select payments.mark_reversed(:'fin', (select payment_id from billing.receipts where id = :'tt1'),
                              'reversed by M-Pesa');
select is((select unwound from billing.job_apply_receipts(50)), 1, 'the job unwinds a reversed held receipt');
select isnt((select unwound_at from payments.payments where trans_id = 'TT1'), null, 'and marks its payment unwound');
select is(pg_temp.decide(:'s1', :'ap2', true), 'stale/receipt_state', 'an assignment waiting on it ends stale');
select is((select state || '/' || coalesce(tenant_id::text, '-') from billing.receipts where id = :'tt1'), 'reversed/-',
          'and changed nothing');

-- reversal of an active receipt
select payments.mark_reversed(:'fin', (select payment_id from billing.receipts where reference = 'TA2'),
                              'reversed by M-Pesa');
select is((select unwound from billing.job_apply_receipts(50)), 1, 'the job unwinds a reversed payment');
select is((select state || '/' || allocated_cents from billing.receipts where reference = 'TA2'), 'reversed/0',
          'its receipt gives back what it paid');
select is((select sum(amount_cents)::bigint from billing.allocations
           where receipt_id = (select id from billing.receipts where reference = 'TA2')), 0::bigint,
          'through a negative allocation');
update payments.payments set unwound_at = null where trans_id = 'TA2';
select is((select unwound from billing.job_apply_receipts(50)), 0,
          'a payment whose unwound mark was lost is not unwound twice');
select isnt((select unwound_at from payments.payments where trans_id = 'TA2'), null, 'and is marked again');
select is((select allocated_cents from billing.receipts where id = :'tw1'), 180000::bigint,
          'and the tenant''s other money takes up the reopened invoice');
select is((select count(*)::integer from audit.log where what = 'billing.receipt_reversed'), 2,
          'each unwind is audited');
select is((select count(*)::integer from core.events where type = 'billing.receipt_reversed'), 2, 'with an event');

-- cash and bank
select tap.throws_hint(format($q$select * from billing.receipt_record(%L, %L, 'cheque', 'S1', 1000, current_date,
                              null)$q$, :'fin', :'b'), 'RD400', 'method_invalid', 'cash or bank only');
select tap.throws_hint(format($q$select * from billing.receipt_record(%L, %L, 'bank', 'S1', 1000,
                              billing.day_of(now()) + 1, null)$q$, :'fin', :'b'), 'RD400', 'day_invalid',
                       'not from tomorrow');
select tap.throws_hint(format($q$select * from billing.receipt_record(%L, %L, 'bank', 'S1', 1000, current_date,
                              null)$q$, :'fin', :'c'), 'RD404', 'account_not_found',
                       'nor for a tenant with no account');
select is((select id is not null and approval_id is null
           from billing.receipt_record(:'fin', :'b', 'bank', 'slip-1', 20000, billing.day_of(now()), 'by transfer')),
          true, 'a bank receipt below the bound applies at once');
select is((select paid_cents from billing.invoices where id = :'ib1'), 20000::bigint, 'and settles');
select tap.throws_hint(format($q$select * from billing.receipt_record(%L, %L, 'bank', ' SLIP-1 ', 5,
                              billing.day_of(now()), null)$q$, :'fin', :'b'), 'RD409', 'receipt_exists',
                       'one slip once, whatever its case');
select approval_id as ap3 from billing.receipt_record(:'fin', :'b', 'cash', 'C-9', 300000, billing.day_of(now()), null)
\gset
select is((select state from billing.receipts where reference = 'C-9'), 'pending', 'above the bound it waits');
select is(pg_temp.decide(:'s1', :'ap3', false), 'rejected', 'a reject');
select is((select state || '/' || hold_reason from billing.receipts where reference = 'C-9'), 'held/approval_rejected',
          'keeps it as evidence');
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay, set_by)
values ('receipt_record', true, now(), 1, 5000, interval '1 day', :'s1');
select approval_id as ap7 from billing.receipt_record(:'fin', :'b', 'cash', 'C-10', 10000, billing.day_of(now()), null)
\gset
select is(pg_temp.decide(:'s1', :'ap7', false), 'rejected', 'a colleague rejects a small entry over the day''s bound');
select id as c10, version as c10_version from billing.receipts where reference = 'C-10' \gset
select tap.throws_hint(format($q$select * from billing.receipt_assign(%L, %L, %L, %s)$q$, :'fin', :'c10', :'b',
                              :c10_version), 'RD403', 'same_approver', 'its recorder cannot assign it');
select approval_id as ap8 from billing.receipt_assign(:'s1', :'c10', :'b', :c10_version) \gset
select is((select a.requested_by from billing.approvals a where a.id = nullif(:'ap8', '')::uuid), :'s1'::uuid,
          'another staff member''s assignment of it waits for approval, even at KSh 100');
select is((select state from billing.receipts where id = :'c10'), 'held', 'and it stays held meanwhile');
select is(pg_temp.decide(:'fin2', :'ap8', false), 'rejected', 'a reject leaves it held');
select id as c9 from billing.receipts where reference = 'C-9' \gset
select tap.throws_hint(format($q$select * from billing.refund_record(%L, %L, 10000, 'RF31A')$q$, :'fin', :'c9'),
                       'RD403', 'same_approver', 'nor refund it');
select approval_id as ap9 from billing.refund_record(:'s1', :'c9', 10000, 'RF31B') \gset
select is((select a.requested_by from billing.approvals a where a.id = nullif(:'ap9', '')::uuid), :'s1'::uuid,
          'and another staff member''s refund of it waits, even at KSh 100');
select is(pg_temp.decide(:'fin2', :'ap9', false), 'rejected', 'a reject gives the reserve back');

-- reassignment
select tap.throws_hint(format($q$select * from billing.receipt_reassign(%L, %L, %L, 'x', null)$q$, :'fin',
                              :'tr1_id', :'a'), 'RD409', 'receipt_state', 'not to the tenant it has');
select tap.throws_hint(format($q$select * from billing.receipt_reassign(%L, %L, %L, ' ', null)$q$, :'fin',
                              :'tr1_id', :'b'), 'RD400', 'reason_invalid', 'a reason is needed');
select is((select id from billing.receipt_reassign(:'fin', :'tr1_id', :'b', 'paid for the other company', null)),
          :'tr1_id'::uuid, 'an active receipt moves at once below the bound');
select is((select tenant_id from billing.receipts where id = :'tr1_id'), :'b'::uuid, 'to the new tenant');
select is((select paid_cents from billing.invoices where id = :'ib1'), 40000::bigint, 'paying its invoice');
select is((select status from billing.invoices where id = :'ia1'), 'paid',
          'while the old tenant''s other money covers the invoice it left');
select is((select count(distinct tenant)::integer from audit.log where what = 'billing.receipt_reassigned'), 2,
          'audited on both tenants');
select approval_id as ap4 from billing.receipt_reassign(:'fin', :'tw1', :'b', 'the fleet changed hands', null) \gset
select is(pg_temp.decide(:'s1', :'ap4', true), 'applied', 'approved, a waiting move applies');
select is((select string_agg(status, ',' order by boundary_on) from billing.invoices where tenant_id = :'a'),
          'open,open', 'the old tenant''s invoices are open again');
select is((select allocated_cents from billing.receipts where id = :'tw1'), 10000::bigint,
          'and the receipt pays only the new tenant');

-- a missed confirmation
select tap.throws_hint(format($q$select * from billing.collection_record(%L, '4999999', 'TM1', 1000, now(), '234564',
                              'missed')$q$, :'fin'), 'RD409', 'shortcode_unlisted', 'only to Rada''s number');
select tap.throws_hint(format($q$select * from billing.collection_record(%L, '4123456', 'ta1', 1000, now(), '234564',
                              'missed')$q$, :'fin'), 'RD409', 'receipt_exists', 'a known TransID, whatever its case');
select tap.throws_hint(format($q$select * from billing.collection_record(%L, '4123456', 'TM1', 1000,
                              now() + interval '1 hour', '234564', 'missed')$q$, :'fin'), 'RD400', 'time_invalid',
                       'not from the future');
select tap.throws_hint(format($q$select * from billing.collection_record(%L, '4123456', 'TM1', 0, now(), '234564',
                              'missed')$q$, :'fin'), 'RD400', 'amount_invalid', 'not nothing');
select tap.throws_hint(format($q$select * from billing.collection_record(%L, '4123456', 'TM1', 2147483648, now(),
                              '234564', 'missed')$q$, :'fin'), 'RD400', 'amount_invalid',
                       'nor more than the column holds');
update billing.settings set verify_mpesa = true;
select is((select id is not null from billing.collection_record(:'fin', '4123456', 'TM1', 15000,
                                                                 now() - interval '2 hours', '234564',
                                                                 'confirmation never came')),
          true, 'a missed confirmation is recorded at once below the bound');
select is((select r.state || '/' || r.tenant_id::text || '/' || p.source
           from billing.receipts r join payments.payments p on p.id = r.payment_id where r.reference = 'TM1'),
          'unverified/' || :'b' || '/manual', 'unverified like any M-Pesa money, from a manual payment');
select isnt((select receipted_at from payments.payments where trans_id = 'TM1'), null,
            'a staff entry marks its payment receipted at once');
select pg_temp.confirm('daraja_billing', 'TM1', 15000, '234564');
select is((select duplicates from payments.job_process_inbox(100)), 1, 'its late confirmation is a duplicate');
select is((select receipted from billing.job_apply_receipts(50)), 0, 'and makes no second receipt');
select approval_id as ap5 from billing.collection_record(:'fin', '4123456', 'TM2', 400000, now() - interval '1 hour',
                                                         'ACC 1', 'from the statement') \gset
select is((select state || '/' || coalesce(tenant_id::text, '-') from billing.receipts where reference = 'TM2'),
          'pending/-', 'above the bound it waits, naming nobody');
select is(pg_temp.decide(:'s1', :'ap5', true), 'applied', 'approved');
select is((select state || '/' || hold_reason from billing.receipts where reference = 'TM2'), 'held/reference_invalid',
          'it is held for staff, as the job would hold it');

-- refunds
select id as tr2 from billing.receipts where reference = 'TR2' \gset
select tap.throws_hint(format($q$select * from billing.refund_record(%L, %L, 7001, 'RF1')$q$, :'fin', :'tr2'),
                       'RD409', 'refund_too_large', 'never more than it holds');
select is((select id is not null from billing.refund_record(:'fin', :'tr2', 5000, 'rf1')), true,
          'a partial refund of a held receipt applies at once');
select is((select refunded_cents from billing.receipts where id = :'tr2'), 5000::bigint,
          'and is taken off what it holds');
select tap.throws_hint(format($q$select * from billing.refund_record(%L, %L, 1000, 'RF1')$q$, :'fin', :'tr2'),
                       'RD409', 'refund_exists', 'one portal reference once');
select tap.throws_hint(format($q$select * from billing.refund_record(%L, %L, 1000, 'RF2')$q$, :'fin', :'tt1'),
                       'RD409', 'receipt_state', 'nothing is refunded from a reversed receipt');
select approval_id as ap6 from billing.refund_record(:'fin', :'tw1', 260000, 'RF3') \gset
select is((select refunded_cents from billing.receipts where id = :'tw1'), 260000::bigint,
          'a waiting refund is reserved at once');
select tap.mk_invoice(:'b', 100000) as ib2 \gset
select billing.account_settle(:'b');
select is((select paid_cents from billing.invoices where id = :'ib2'), 30000::bigint, 'so settling never spends it');
select is(pg_temp.decide(:'s1', :'ap6', false), 'rejected', 'a reject');
select is((select state from billing.refunds where mpesa_reference = 'RF3') || '/'
          || (select refunded_cents from billing.receipts where id = :'tw1')::text, 'rejected/0',
          'gives the reserve back');
select is((select paid_cents from billing.invoices where id = :'ib2'), 100000::bigint, 'and the money pays again');

-- the daily reconciliation
select billing.day_of(paid_at) as d1 from billing.receipts where reference = 'TA1' \gset
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, account_ref, state)
select 'TZ9', 'daraja_billing', 1000, paid_at, current_date, '4123456', '123459', 'collection'
from billing.receipts where reference = 'TA1';
select is((select state from billing.mpesa_receipts_for_day(:'fin', :'d1') where trans_id = 'TA2'), 'reversed',
          'the day lists a reversed receipt');
select is((select receipt_id from billing.mpesa_receipts_for_day(:'fin', :'d1') where trans_id = 'TZ9'), null::uuid,
          'and money the job has not taken yet');
select is((select string_agg(trans_id, ',') from billing.mpesa_receipts_for_day(:'fin', :'d1', 'TA2', 2)),
          (select string_agg(trans_id, ',' order by trans_id)
           from (select d.trans_id from billing.mpesa_receipts_for_day(:'fin', :'d1') d where d.trans_id > 'TA2'
                 order by d.trans_id limit 2) x),
          'a page after a TransID, in TransID order');
select is((select (r.receipts, r.amount_cents)::text from billing.reconciliation_record(:'fin', :'d1', 3, 100, null) r),
          (select (count(*)::integer, sum(d.amount_cents)::bigint)::text
           from billing.mpesa_receipts_for_day(:'fin', :'d1') d),
          'the record counts Rada''s side itself');
select is((select diff_receipts from billing.reconciliation_record(:'fin', :'d1', 0, 0, 'again')),
          -(select count(*)::integer from billing.mpesa_receipts_for_day(:'fin', :'d1')),
          'and the difference is the statement less Rada');
select is((select count(*)::integer from billing.reconciliations where day = :'d1'), 2, 'every record is kept');
select tap.throws_hint(format($q$select * from billing.reconciliation_record(%L, billing.day_of(now()) + 1, 0, 0,
                              null)$q$, :'fin'), 'RD400', 'day_invalid', 'not for tomorrow');
select tap.throws_hint(format($q$select * from billing.mpesa_receipts_for_day(%L, %L)$q$, :'owner_a', :'d1'),
                       'RD403', 'not_staff', 'a member cannot read the day');

-- one bad row never stops a page
create function tap.poison_receipt() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
    if new.reference = 'TP1' then
        raise exception 'poison' using errcode = 'RD409', hint = 'poison_row';
    end if;
    return new;
end $$;
create trigger receipts_poison before insert on billing.receipts
    for each row execute function tap.poison_receipt();
select pg_temp.confirm('daraja_billing', 'TP1', 1000, '123459');
select pg_temp.confirm('daraja_billing', 'TP2', 1000, '123459');
select payments.job_process_inbox(100);
select is((select (receipted, set_aside)::text from billing.job_apply_receipts(50)), '(2,1)',
          'one bad row is set aside and the rest of the page goes on');
select is((select sqlstate || '/' || hint || '/' || attempts from billing.intake_errors), 'RD409/poison_row/1',
          'with its code and hint');
select is((select set_aside from billing.job_apply_receipts(50)), 0, 'and it is skipped until its retry');
drop trigger receipts_poison on billing.receipts;
update billing.intake_errors set retry_at = now(), last_at = now();
select is((select receipted from billing.job_apply_receipts(50)), 1, 'after the fix it is taken');
select is((select count(*)::integer from billing.intake_errors), 0, 'and its set-aside row goes');

-- a subject whose last requests did not apply
select approval_id as ap10 from billing.receipt_record(:'fin', :'b', 'cash', 'C-11', 10000, billing.day_of(now()), null)
\gset
select is(pg_temp.withdraw(:'fin', :'ap10'), 'withdrawn', 'the recorder withdraws a waiting entry');
select id as c11 from billing.receipts where reference = 'C-11' \gset
select approval_id as ap11 from billing.receipt_assign(:'fin', :'c11', :'b', null) \gset
select is((select a.requested_by from billing.approvals a where a.id = nullif(:'ap11', '')::uuid), :'fin'::uuid,
          'then their own assignment of it waits, though a withdrawal refuses nobody');
select is(pg_temp.withdraw(:'fin', :'ap11'), 'withdrawn', 'withdrawn too');
select approval_id as ap12 from billing.receipt_assign(:'s1', :'c11', :'b', null) \gset
select is((select a.requested_by from billing.approvals a where a.id = nullif(:'ap12', '')::uuid), :'s1'::uuid,
          'and so does a colleague''s');
select is(pg_temp.decide(:'fin2', :'ap12', false), 'rejected', 'rejected');

select approval_id as ap13 from billing.receipt_record(:'fin', :'b', 'cash', 'C-12', 10000, billing.day_of(now()), null)
\gset
select is(pg_temp.decide(:'fin2', :'ap13', false), 'rejected', 'B rejects A''s entry');
select id as c12 from billing.receipts where reference = 'C-12' \gset
select approval_id as ap14 from billing.receipt_assign(:'s1', :'c12', :'b', null) \gset
select is(pg_temp.decide(:'fin2', :'ap14', false), 'rejected', 'and D rejects C''s assignment of it');
select tap.throws_hint(format($q$select * from billing.receipt_assign(%L, %L, %L, null)$q$, :'fin', :'c12', :'b'),
                       'RD403', 'same_approver', 'A is still refused, after a later reject of someone else');
select tap.throws_hint(format($q$select * from billing.receipt_assign(%L, %L, %L, null)$q$, :'s1', :'c12', :'b'),
                       'RD403', 'same_approver', 'and so is C');
select approval_id as ap15 from billing.receipt_assign(:'fin2', :'c12', :'b', null) \gset
select is((select a.requested_by from billing.approvals a where a.id = nullif(:'ap15', '')::uuid), :'fin2'::uuid,
          'a third staff member''s assignment waits');
select is(pg_temp.decide(:'s1', :'ap15', true), 'applied', 'and is approved');
select is((select state from billing.receipts where id = :'c12'), 'active', 'so the receipt is active');
select is((select id is not null and approval_id is null
           from billing.receipt_reassign(:'fin', :'c12', :'a', 'paid for the other company', null)),
          true, 'and the applied request ends the run: A''s own move of it applies at once');

select approval_id as ap17
from billing.receipt_record(:'fin', :'b', 'cash', 'C-13', 200000, billing.day_of(now()), null)
\gset
select is(pg_temp.decide(:'fin2', :'ap17', false), 'rejected', 'B rejects A''s KSh 2,000 entry');
select id as c13 from billing.receipts where reference = 'C-13' \gset
select approval_id as ap18 from billing.refund_record(:'s1', :'c13', 10000, 'RF33A') \gset
select is((select a.requested_by from billing.approvals a where a.id = nullif(:'ap18', '')::uuid), :'s1'::uuid,
          'C''s KSh 100 refund of it waits');
select is(pg_temp.decide(:'fin2', :'ap18', true), 'applied', 'and D approves it');
select tap.throws_hint(format($q$select * from billing.receipt_assign(%L, %L, %L, null)$q$, :'fin', :'c13', :'b'),
                       'RD403', 'same_approver', 'an applied refund does not end the run: A is still refused');
select approval_id as ap19 from billing.receipt_assign(:'s1', :'c13', :'b', null) \gset
select is((select a.requested_by from billing.approvals a where a.id = nullif(:'ap19', '')::uuid), :'s1'::uuid,
          'and C''s assignment of the rest waits');
select is(pg_temp.decide(:'fin2', :'ap19', true), 'applied', 'D approves the assignment');
select is((select id is not null and approval_id is null
           from billing.receipt_reassign(:'fin', :'c13', :'a', 'paid for the other company', null)),
          true, 'which ends the run: A''s own move of it applies at once');

select * from finish();
