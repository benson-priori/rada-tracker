-- Money in, the tables: Rada's shortcode list, the collection payment, receipts, allocations, refunds and
-- reconciliations, with the checks and guard triggers that hold their rules whatever procedure writes them.
-- The procedures' own cases are in the money-in procedure tests; conventions.sql covers RLS and ownership.
-- Fixtures are built as the superuser, so these cases reach the constraints and triggers directly.
select plan(51);

select tap.mk_user('staff', 'super') as s1 \gset
select tap.mk_user('staff', 'super') as s2 \gset
select tap.mk_tenant() as t1 \gset
select tap.mk_tenant() as t2 \gset
select tap.mk_invoice(:'t1') as inv1 \gset
select tap.mk_invoice(:'t2') as inv2 \gset

-- shortcodes
select throws_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, advertised, added_by)
                         values ('4123456', 'paybill', 'Rada main', true, %L)$q$, :'s1'), '23514', null,
                 'an advertised paybill names who asked and who approved');
select throws_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, advertised, added_by,
                           advertise_asked_by, advertise_asked_at, advertise_approved_by, advertised_at)
                         values ('4123456', 'paybill', 'Rada main', true, %L, %L, now(), %L, now())$q$,
                        :'s1', :'s1', :'s1'), '23514', null, 'the asker cannot approve the advertisement');
select lives_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, advertised, added_by,
                          advertise_asked_by, advertise_asked_at, advertise_approved_by, advertised_at)
                        values ('4123456', 'paybill', 'Rada main', true, %L, %L, now(), %L, now())$q$,
                       :'s1', :'s1', :'s2'), 'an advertised paybill, asked by one and approved by another');
select throws_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, advertised, added_by,
                           advertise_asked_by, advertise_asked_at, advertise_approved_by, advertised_at)
                         values ('4123457', 'paybill', 'Second', true, %L, %L, now(), %L, now())$q$,
                        :'s1', :'s1', :'s2'), '23505', null, 'a second advertised paybill is refused');
select throws_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, advertised, added_by,
                           advertise_asked_by, advertise_asked_at, advertise_approved_by, advertised_at)
                         values ('512345', 'till', 'Till', true, %L, %L, now(), %L, now())$q$,
                        :'s1', :'s1', :'s2'), '23514', null, 'a till cannot be advertised');
select throws_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, added_by,
                           advertise_asked_by, advertise_asked_at)
                         values ('512345', 'till', 'Till', %L, %L, now())$q$, :'s1', :'s1'), '23514', null,
                 'nor asked for');
select throws_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, added_by)
                         values ('41234567', 'paybill', 'Eight', %L)$q$, :'s1'), '23514', null,
                 'eight digits is not a shortcode');
select throws_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, added_by)
                         values ('512346', 'till', 'Bad%s', %L)$q$, chr(8238), :'s1'), '23514', null,
                 'a bidi control in a label is refused');
select lives_ok(format($q$insert into core.collection_shortcodes(shortcode, kind, label, added_by)
                        values ('512345', 'till', 'Till', %L)$q$, :'s1'), 'a till, not advertised');
select tap.throws_hint($q$update core.collection_shortcodes set kind = 'till' where shortcode = '4123456'$q$,
                       'RD403', 'shortcode_immutable', 'the kind is fixed');
select tap.throws_hint($q$delete from core.collection_shortcodes where shortcode = '512345'$q$,
                       'RD403', 'shortcode_immutable', 'a shortcode is never deleted');
select tap.throws_hint($q$truncate core.collection_shortcodes cascade$q$,
                       'RD403', 'shortcode_immutable', 'nor truncated');
select throws_ok(format($q$update core.collection_shortcodes set retire_asked_by = %L, retire_asked_at = now(),
                          retire_approved_by = %L, retired_at = now() where shortcode = '512345'$q$, :'s1', :'s1'),
                 '23514', null, 'the asker cannot approve the retirement');
select throws_ok(format($q$update core.collection_shortcodes set retire_asked_by = %L, retire_asked_at = now(),
                          retire_approved_by = %L, retired_at = now() where shortcode = '4123456'$q$, :'s1', :'s2'),
                 '23514', null, 'an advertised paybill cannot be retired while advertised');
select lives_ok(format($q$update core.collection_shortcodes set retire_asked_by = %L, retire_asked_at = now()
                         where shortcode = '512345'$q$, :'s1'), 'a retirement is asked');
select lives_ok($q$update core.collection_shortcodes set retire_asked_by = null, retire_asked_at = null
                   where shortcode = '512345'$q$, 'and may be withdrawn before approval');
select lives_ok(format($q$update core.collection_shortcodes set retire_asked_by = %L, retire_asked_at = now(),
                          retire_approved_by = %L, retired_at = now() where shortcode = '512345'$q$, :'s1', :'s2'),
                'another staff member approves it');
select tap.throws_hint($q$update core.collection_shortcodes set version = version + 1 where shortcode = '512345'$q$,
                       'RD403', 'shortcode_immutable', 'a retired shortcode is fixed whole');

-- payments
select throws_ok(format($q$insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time,
                          operating_day, shortcode, state) values (%L, 'TXT1', 'daraja_billing', 100, now(),
                          current_date, '4123456', 'collection')$q$, :'t1'), '23514', null,
                 'a collection payment has no tenant');
select lives_ok($q$insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode,
                   account_ref, state) values ('TXBIG', 'daraja_billing', 30000000, now(), current_date, '4123456',
                   '482918', 'collection')$q$, 'a collection may exceed a fare''s ceiling');
select throws_ok($q$insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode,
                    state) values ('TXFARE', 'daraja_c2b', 30000000, now(), current_date, '600000', 'unmatched')$q$,
                 '23514', null, 'a fare may not');
select throws_ok($q$insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode,
                    state) values ('TXNONE', 'daraja_billing', 0, now(), current_date, '4123456', 'collection')$q$,
                 '23514', null, 'nor a collection of nothing');
select lives_ok($q$insert into payments.inbox(source, raw) values ('daraja_billing', '\x7b7d')$q$,
                'the billing door is an inbox source');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, account_ref, state)
values ('TXA1', 'daraja_billing', 150000, now(), current_date, '4123456', '482918', 'collection')
returning id as pay1 \gset
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, account_ref, state)
values ('TXH1', 'daraja_c2b', 5000, now(), current_date, '4123456', 'KDA123', 'collection')
returning id as pay2 \gset

-- receipts
select throws_ok(format($q$insert into billing.receipts(tenant_id, method, payment_id, reference, account_ref,
                          amount_cents, paid_at, state) values (%L, 'mpesa', %L, 'TXA1', '482918', 150000, now(),
                          'active')$q$, :'t1', :'pay1'), '23514', null, 'an unverified M-Pesa receipt cannot be active');
insert into billing.receipts(tenant_id, method, payment_id, reference, account_ref, amount_cents, paid_at, state)
values (:'t1', 'mpesa', :'pay1', 'TXA1', '482918', 150000, now(), 'unverified') returning id as r1 \gset
select lives_ok(format($q$update billing.receipts set state = 'active', verified_by = 'pull', verified_at = now()
                         where id = %L$q$, :'r1'), 'verified by Pull, it is active');
select tap.throws_hint(format($q$update billing.receipts set amount_cents = 1 where id = %L$q$, :'r1'),
                       'RD403', 'billing_immutable', 'the amount is fixed');
select tap.throws_hint(format($q$update billing.receipts set verified_by = 'off' where id = %L$q$, :'r1'),
                       'RD403', 'billing_immutable', 'a verification is fixed once given');
select tap.throws_hint(format($q$update billing.receipts set state = 'unverified' where id = %L$q$, :'r1'),
                       'RD403', 'billing_immutable', 'states only move forward');
select throws_ok(format($q$update billing.receipts set allocated_cents = 150001 where id = %L$q$, :'r1'),
                 '23514', null, 'a receipt never pays more than its amount');
select throws_ok(format($q$update billing.receipts set allocated_cents = 100000, refunded_cents = 50001
                          where id = %L$q$, :'r1'), '23514', null, 'nor pays and returns more than its amount');
select tap.throws_hint(format($q$delete from billing.receipts where id = %L$q$, :'r1'),
                       'RD403', 'billing_immutable', 'a receipt is never deleted');
select throws_ok(format($q$insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state)
                          values (%L, 'cash', 'RB-1', 1000, now(), 'active')$q$, :'t1'), '23514', null,
                 'cash needs the staff member who recorded it');
select lives_ok(format($q$insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state,
                         recorded_by) values (%L, 'bank', 'SLIP-9', 1000, now(), 'pending', %L)$q$, :'t1', :'s1'),
                'a bank receipt waits for its second staff member');
select throws_ok(format($q$insert into billing.receipts(tenant_id, method, reference, amount_cents, paid_at, state,
                          recorded_by) values (%L, 'bank', 'SLIP-9', 1000, now(), 'pending', %L)$q$, :'t2', :'s1'),
                 '23505', null, 'one bank slip is recorded once');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, account_ref, state)
values ('TXM1', 'manual', 7000, now(), current_date, '4123456', '999999', 'collection') returning id as pay3 \gset
select lives_ok(format($q$insert into billing.receipts(method, payment_id, reference, account_ref, amount_cents,
                         paid_at, state) values ('mpesa', %L, 'TXM1', '999999', 7000, now(), 'pending')$q$, :'pay3'),
                'a staff entry for a number naming nobody waits with no tenant');
select lives_ok($q$update billing.receipts set state = 'reversed' where reference = 'TXM1'$q$,
                'and may be reversed while it waits');
insert into billing.receipts(method, payment_id, reference, account_ref, amount_cents, paid_at, state, hold_reason)
values ('mpesa', :'pay2', 'TXH1', 'KDA123', 5000, now(), 'held', 'wrong_door') returning id as r2 \gset
select throws_ok(format($q$update billing.receipts set tenant_id = %L, state = 'active', hold_reason = null
                          where id = %L$q$, :'t2', :'r2'), '23514', null,
                 'a held M-Pesa receipt cannot be assigned active without verification');
select lives_ok(format($q$update billing.receipts set tenant_id = %L, state = 'unverified', hold_reason = null
                         where id = %L$q$, :'t2', :'r2'), 'it is assigned as unverified');
select lives_ok(format($q$update billing.receipts set tenant_id = %L where id = %L$q$, :'t2', :'r1'),
                'an active receipt is reassigned');
select tap.throws_hint(format($q$update billing.receipts set tenant_id = null where id = %L$q$, :'r1'),
                       'RD403', 'billing_immutable', 'a tenant is never cleared');
update billing.receipts set allocated_cents = 1000 where id = :'r1';
select tap.throws_hint(format($q$update billing.receipts set tenant_id = %L where id = %L$q$, :'t1', :'r1'),
                       'RD403', 'billing_immutable', 'nor changed while money is allocated');
update billing.receipts set allocated_cents = 0 where id = :'r1';
select lives_ok(format($q$update billing.receipts set tenant_id = %L where id = %L$q$, :'t1', :'r1'),
                'once released, it moves');

-- allocations
select lives_ok(format($q$insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
                         values (%L, %L, %L, 1000, 'settle')$q$, :'r1', :'inv1', :'t1'), 'an allocation');
select throws_ok(format($q$insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
                          values (%L, %L, %L, 1000, 'settle')$q$, :'r1', :'inv1', :'t2'), '23503', null,
                 'its tenant is the invoice''s');
select tap.throws_hint($q$update billing.allocations set amount_cents = 2$q$, 'RD403', 'billing_immutable',
                       'allocations are append-only');
set constraints billing.allocations_receipt_tenant immediate;
select tap.throws_hint(format($q$insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents,
                              reason) values (%L, %L, %L, 1000, 'settle')$q$, :'r1', :'inv2', :'t2'),
                       'RD403', 'billing_immutable', 'one tenant''s receipt never pays another''s invoice');
select tap.throws_hint(format($q$insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents,
                              reason) values (%L, %L, %L, 1000, 'settle')$q$, :'r2', :'inv2', :'t2'),
                       'RD403', 'billing_immutable', 'and an unverified receipt pays nothing');
select lives_ok(format($q$insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
                         values (%L, %L, %L, -1000, 'reversal')$q$, :'r1', :'inv1', :'t1'),
                'a release is checked by its writer, not here');

-- refunds and reconciliations
insert into billing.refunds(receipt_id, amount_cents, mpesa_reference, state, recorded_by)
values (:'r1', 500, 'RFD1', 'pending', :'s1') returning id as f1 \gset
select lives_ok(format($q$update billing.refunds set state = 'applied', decided_at = now() where id = %L$q$, :'f1'),
                'a pending refund is decided');
select tap.throws_hint(format($q$update billing.refunds set state = 'rejected' where id = %L$q$, :'f1'),
                       'RD403', 'billing_immutable', 'once');
insert into billing.reconciliations(day, receipts, amount_cents, statement_receipts, statement_amount_cents, by_user)
values (current_date, 1, 150000, 1, 150000, :'s1');
select tap.throws_hint($q$delete from billing.reconciliations$q$, 'RD403', 'billing_immutable',
                       'reconciliations are append-only');

select * from finish();
