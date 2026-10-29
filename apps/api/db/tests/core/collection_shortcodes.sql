-- Collection shortcodes and the money-in intake (spec sections 5.1 to 5.3): core.collection_shortcode_add, the
-- advertise and retire pairs (083 to 087, SEC-39, SEC-40 and SEC-42), fleet.vehicle_set_payment_target's
-- reserve, payments.job_process_inbox's collections, and payments.mark_reversed.
select plan(81);

select tap.staff_trust(tap.mk_user('staff', 'super')) as s1 \gset
select tap.staff_trust(tap.mk_user('staff', 'super')) as s2 \gset
select tap.mk_user('staff', 'super') as s3 \gset
select tap.mk_user('staff', 'finance') as fin \gset
select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'till', '174379');
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v2', 'till', '600100');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days';
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v2', 'till', '600101');

-- add
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '4123456', 'paybill', 'Main')$q$, :'owner_a'),
                       'RD403', 'not_staff', 'a member cannot list a shortcode');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '4123456', 'paybill', 'Main')$q$, :'fin'),
                       'RD403', 'permission_denied', 'finance cannot list a shortcode');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '41234567', 'paybill', 'Main')$q$, :'s1'),
                       'RD400', 'shortcode_invalid', 'eight digits is not a shortcode');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '4123456', 'bank', 'Main')$q$, :'s1'),
                       'RD400', 'kind_invalid', 'a bank is not a kind');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '4123456', 'paybill', %L)$q$, :'s1',
                              'Ma' || chr(8238) || 'in'), 'RD400', 'label_invalid', 'a bidi control in a label');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '4123456', 'paybill', '  ')$q$, :'s1'),
                       'RD400', 'label_invalid', 'a blank label');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '174379', 'till', 'Taken')$q$, :'s1'),
                       'RD409', 'shortcode_in_use', 'a number a vehicle is paid through is refused');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '600100', 'till', 'Was')$q$, :'s1'),
                       'RD409', 'shortcode_in_use', 'so is one a vehicle was paid through before');

select payments.inbox_append('daraja_billing', '\x7b7d'::bytea) as in1 \gset
select payments.inbox_mark_parsed(:in1, 'RB1', format('{"amount_cents": 250000, "trans_time": "%s", "shortcode": "4123456", "account_ref": "100009"}', now() - interval '5 minutes')::jsonb);
select is((select mismatched from payments.job_process_inbox(100)), 1, 'billing-door money for an unlisted number');
select is((select status || '/' || error from payments.inbox where id = :in1), 'mismatch/not_a_collection_shortcode',
          'is kept as a mismatch, not a payment');
select is((select count(*)::integer from payments.payments where trans_id = 'RB1'), 0, 'and no payment is made');

select is((core.collection_shortcode_add(:'s1', '4123456', 'paybill', ' Main ')).label, 'Main', 'a paybill is listed');
select is((select status from payments.inbox where id = :in1), 'parsed', 'its waiting billing-door rows go back to parsed');
select is((select count(*)::integer from audit.log where what = 'core.collection_shortcode_added'
           and (meta ->> 'rerouted')::integer = 1), 1, 'audited with the rows sent back');
select is((core.collection_shortcode_add(:'s1', '4123456', 'paybill', 'Main')).version, 1,
          'the same call again returns the row and writes nothing');
select is((select count(*)::integer from audit.log where what = 'core.collection_shortcode_added'), 1, 'no second audit');
select tap.throws_hint(format($q$select core.collection_shortcode_add(%L, '4123456', 'paybill', 'Other')$q$, :'s1'),
                       'RD409', 'shortcode_listed', 'listing it with another label is refused');
select is((select collected from payments.job_process_inbox(100)), 1, 'the re-routed row becomes a collection');
select is((select state || '/' || source || '/' || coalesce(tenant_id::text, '-') from payments.payments
           where trans_id = 'RB1'), 'collection/daraja_billing/-', 'with no tenant, from the billing door');

-- the fleet side
select tap.throws_hint(format($q$select fleet.vehicle_set_payment_target(%L, %L, %L, 'paybill', null, '4123456', 'X1')$q$,
                              :'owner_a', :'a', :'v1'), 'RD409', 'shortcode_reserved',
                       'a vehicle cannot be pointed at a listed paybill');
select lives_ok(format($q$select core.collection_shortcode_add(%L, '512345', 'till', 'Counter')$q$, :'s1'), 'a till');
select tap.throws_hint(format($q$select fleet.vehicle_set_payment_target(%L, %L, %L, 'till', '512345')$q$,
                              :'owner_a', :'a', :'v1'), 'RD409', 'shortcode_reserved', 'nor at a listed till');

-- intake
select payments.inbox_append('daraja_c2b', '\x7b7d'::bytea) as in2 \gset
select payments.inbox_mark_parsed(:in2, 'RB2', format('{"amount_cents": 5000, "trans_time": "%s", "shortcode": "4123456", "account_ref": "KDA001A"}', now() - interval '5 minutes')::jsonb);
select payments.inbox_append('daraja_billing', '\x7b7d'::bytea) as in3 \gset
select payments.inbox_mark_parsed(:in3, 'RB3', format('{"amount_cents": 30000000, "trans_time": "%s", "shortcode": "4123456", "account_ref": "100009"}', now() - interval '10 days')::jsonb);
select payments.inbox_append('daraja_c2b', '\x7b7d'::bytea) as in4 \gset
select payments.inbox_mark_parsed(:in4, 'RB4', format('{"amount_cents": 30000000, "trans_time": "%s", "shortcode": "174379"}', now() - interval '5 minutes')::jsonb);
select payments.inbox_append('daraja_billing', '\x7b7d'::bytea) as in5 \gset
select payments.inbox_mark_parsed(:in5, 'RB5', format('{"amount_cents": 60000000, "trans_time": "%s", "shortcode": "4123456"}', now() - interval '5 minutes')::jsonb);
select results_eq('select collected, rejected from payments.job_process_inbox(100)', 'values (3, 1)',
                  'three collections, and a fare over the bound rejected');
select is((select state || '/' || source from payments.payments where trans_id = 'RB2'), 'collection/daraja_c2b',
          'money to a listed number through the fare door is still a collection');
select is((select state from payments.payments where trans_id = 'RB3'), 'collection',
          'an old collection over the fare bound is kept, not rejected');
select is((select state from payments.payments where trans_id = 'RB4'), 'rejected', 'a fare over its bound is rejected');
select is((select state from payments.payments where trans_id = 'RB5'), 'collection',
          'a collection over the adapter''s ceiling is kept too: the statement is its bound');
select ok(payments.trans_time_plausible(now(), now() - interval '7 days'), 'seven days is plausible');
select ok(not payments.trans_time_plausible(now(), now() - interval '7 days 1 second'), 'a second more is not');
select ok(not payments.trans_time_plausible(null, now()), 'no time is not plausible');

-- advertising: one person asks, another approves
select identity.bootstrap_actor() as boot \gset
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '512345', true, 1)$q$, :'s1'),
                       'RD409', 'shortcode_not_advertisable', 'a till is never asked for');
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '999999', true, 1)$q$, :'s1'),
                       'RD404', 'shortcode_not_found', 'an unlisted number');
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '4123456', true, 7)$q$, :'s1'),
                       'RD409', 'version_conflict', 'a stale version');
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '4123456', true, 1)$q$, :'boot'),
                       'RD403', 'permission_denied', 'the setup account asks nothing');
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '4123456', true, 1)$q$, :'s3'),
                       'RD403', 'staff_untrusted', 'nor does an account in its first 72 hours');
select is((select (r).advertised::text || '/' || ((r).advertise_asked_by = :'s1')::text
           from (select core.collection_shortcode_set_advertised(:'s1', '4123456', true, 1) r) x), 'false/true', 'an ask advertises nothing');
select is((core.collection_shortcode_set_advertised(:'s1', '4123456', true, 9)).version, 2, 'asking again returns the row, whatever the version');
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '4123456', true, 2)$q$, :'s2'),
                       'RD409', 'advertise_asked', 'someone else''s ask waits for its decision');
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123456', true, 'ok', 2)$q$, :'s1'),
                       'RD403', 'same_approver', 'the asker cannot approve');
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123456', true, 'ok', 2)$q$, :'boot'),
                       'RD403', 'permission_denied', 'nor can the setup account');
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123456', true, 'ok', 2)$q$, :'s3'),
                       'RD403', 'staff_untrusted', 'nor an account in its first 72 hours');
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123456', true, 'ok', 1)$q$, :'s2'),
                       'RD409', 'version_conflict', 'an approval of a stale version');
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123456', true, %L, 2)$q$, :'s2', 'ok' || chr(8238)),
                       'RD400', 'reason_invalid', 'a reason with a bidi control is refused');
select ok((core.collection_shortcode_advertise_approve(:'s2', '4123456', true, 'agreed', 2)).advertised, 'another staff member advertises it');
select is((core.collection_shortcode_advertise_approve(:'s2', '4123456', true, 'agreed', 2)).version, 3, 'approving again returns the row');
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123456', true, 'ok', 3)$q$, :'s1'),
                       'RD409', 'advertise_not_asked', 'nothing to approve once it is advertised');

-- the proof: Safaricom's confirmation at the billing door
select lives_ok(format($q$select core.collection_shortcode_add(%L, '4123457', 'paybill', 'Second')$q$, :'s1'),
                'a second paybill');
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '4123457', true, 1)$q$, :'s2'),
                       'RD409', 'shortcode_unproven', 'a paybill no confirmation has reached is never asked for');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state)
values ('RQ1', 'manual', 1000, now(), current_date, '4123457', 'collection'),
       ('RQ2', 'daraja_c2b', 1000, now(), current_date, '4123457', 'collection'),
       ('RQ3', 'daraja_c2b', 1000, now(), current_date, '4123457', 'unmatched');
select tap.throws_hint(format($q$select core.collection_shortcode_set_advertised(%L, '4123457', true, 1)$q$, :'s2'),
                       'RD409', 'shortcode_unproven', 'a staff entry, the fare door or a fare proves nothing');
insert into payments.payments(trans_id, source, amount_cents, trans_time, operating_day, shortcode, state)
values ('RQ4', 'daraja_billing', 1000, now(), current_date, '4123457', 'collection') returning id as rq4 \gset
select is((core.collection_shortcode_set_advertised(:'s2', '4123457', true, 1)).advertise_asked_by, :'s2'::uuid,
          'a confirmation at the billing door proves it');
update payments.payments set state = 'reversed' where id = :'rq4';
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123457', true, 'moving', 2)$q$, :'s1'),
                       'RD409', 'shortcode_unproven', 'approving checks the proof again');
update payments.payments set state = 'collection' where id = :'rq4';
select ok((core.collection_shortcode_advertise_approve(:'s1', '4123457', true, 'moving', 2)).advertised, 'approved, the advertisement moves');
select results_eq($q$select shortcode from core.collection_shortcodes where advertised$q$, $q$values ('4123457')$q$,
                  'withdrawing the other in the same call');
select is((select advertise_asked_by is null and advertise_approved_by is null and version = 4
           from core.collection_shortcodes where shortcode = '4123456'), true, 'which forgets who chose it');

-- a refusal
select is((core.collection_shortcode_set_advertised(:'s1', '4123456', true, 4)).version, 5, 'a new ask');
select is((core.collection_shortcode_advertise_approve(:'s2', '4123456', false, 'not now', 5)).advertise_asked_at, null::timestamptz,
          'another person refuses it, with a reason');
select is((select count(*)::integer from audit.log where what = 'core.collection_shortcode_advertise_refused'), 1,
          'and the refusal is audited');
select is((core.collection_shortcode_set_advertised(:'s1', '4123456', true, 6)).version, 7, 'asked again');

-- retiring
select tap.throws_hint(format($q$select core.collection_shortcode_retire(%L, '4123457', true, 'moving', 3)$q$, :'s1'),
                       'RD409', 'shortcode_advertised', 'the advertised paybill cannot be asked for');
select tap.throws_hint(format($q$select core.collection_shortcode_retire(%L, '4123456', true, 'closing', 7)$q$, :'boot'),
                       'RD403', 'permission_denied', 'the setup account asks no retirement');
select tap.throws_hint(format($q$select core.collection_shortcode_retire(%L, '4123456', true, 'closing', 7)$q$, :'s3'),
                       'RD403', 'staff_untrusted', 'nor does an account in its first 72 hours');
select tap.throws_hint(format($q$select core.collection_shortcode_retire_approve(%L, '4123456', true, 'ok', 7)$q$, :'s2'),
                       'RD409', 'retire_not_asked', 'nothing to approve before an ask');
select tap.throws_hint(format($q$select core.collection_shortcode_retire(%L, '4123456', true, %L, 7)$q$, :'s1', 'closing' || chr(8238)),
                       'RD400', 'reason_invalid', 'so is an ask''s');
select is((core.collection_shortcode_retire(:'s1', '4123456', true, 'closing it', 7)).retire_asked_by, :'s1'::uuid, 'a retirement is asked');
select tap.throws_hint(format($q$select core.collection_shortcode_retire(%L, '4123456', true, 'me too', 8)$q$, :'s2'),
                       'RD409', 'retire_asked', 'a second ask by someone else is refused');
select tap.throws_hint(format($q$select core.collection_shortcode_advertise_approve(%L, '4123456', true, 'ok', 8)$q$, :'s2'),
                       'RD409', 'shortcode_not_advertisable', 'an ask to advertise it is not approved meanwhile');
select tap.throws_hint(format($q$select core.collection_shortcode_retire_approve(%L, '4123456', true, 'ok', 8)$q$, :'s1'),
                       'RD403', 'same_approver', 'the asker cannot approve');
select tap.throws_hint(format($q$select core.collection_shortcode_retire_approve(%L, '4123456', true, 'ok', 8)$q$, :'boot'),
                       'RD403', 'permission_denied', 'nor can the setup account');
select tap.throws_hint(format($q$select core.collection_shortcode_retire_approve(%L, '4123456', true, 'ok', 8)$q$, :'s3'),
                       'RD403', 'staff_untrusted', 'nor an account in its first 72 hours');
select tap.throws_hint(format($q$select core.collection_shortcode_retire_approve(%L, '4123456', true, %L, 8)$q$, :'s2', 'ok' || chr(8238)),
                       'RD400', 'reason_invalid', 'and an approval''s');
select ok((core.collection_shortcode_retire_approve(:'s2', '4123456', true, 'agreed', 8)).retired_at is not null, 'another staff member retires it');
select is((core.collection_shortcode_retire_approve(:'s2', '4123456', true, 'agreed', 8)).version, 9, 'approving again returns the row');
select is((select advertise_asked_at from core.collection_shortcodes where shortcode = '4123456'), null::timestamptz,
          'retiring clears the ask to advertise it');

select payments.inbox_append('daraja_billing', '\x7b7d'::bytea) as in6 \gset
select payments.inbox_mark_parsed(:in6, 'RB6', format('{"amount_cents": 1000, "trans_time": "%s", "shortcode": "4123456"}', now() + interval '1 second')::jsonb);
select payments.inbox_append('daraja_billing', '\x7b7d'::bytea) as in7 \gset
select payments.inbox_mark_parsed(:in7, 'RB7', format('{"amount_cents": 1000, "trans_time": "%s", "shortcode": "4123456"}', now() - interval '1 hour')::jsonb);
select results_eq('select collected, mismatched from payments.job_process_inbox(100)', 'values (1, 1)',
                  'after retirement, money paid before it is still a collection and money after is a mismatch');
select is((select status from payments.inbox where id = :in6), 'mismatch', 'the later one');

select is((core.collection_shortcode_retire(:'s1', '4123457', false, 'nothing asked', 9)).version, 3,
          'withdrawing when nothing is asked writes nothing');
select is((core.collection_shortcode_retire(:'s1', '512345', true, 'closing', 1)).version, 2, 'the till is asked for');
select ok((core.collection_shortcode_retire_approve(:'s2', '512345', false, 'still in use', 2)).retire_asked_at is null, 'a refusal clears the ask');
select is((core.collection_shortcode_set_advertised(:'s2', '4123457', false, 3)).advertised, false, 'one person withdraws the advertisement');
select is((select count(*)::integer from audit.log where what = 'core.collection_shortcode_advertised'), 3,
          'audited like the two approvals');

-- reversal
select is((payments.mark_reversed(:'fin', (select id from payments.payments where trans_id = 'RB2'), 'reversed by M-Pesa')).state,
          'reversed', 'a collection payment can be marked reversed');

select * from finish();
