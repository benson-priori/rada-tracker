-- The money path end to end: nothing judged at the door, deduplication on TransID, resolution against the
-- payment target in force at the payment's own time, a trip decided only once the trips around the payment are
-- final, the manual corrections, and the day's invariants.
select plan(111);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as scoped_a \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.mk_member(:'a', :'scoped_a', 'manager', array['KDA 001A']);
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 003A', null)).id as v3 \gset
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'till', '174379');
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v2', 'paybill', null, '400200', 'KDA002A');
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v3', 'till', '600100');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days';
select now() - interval '2 hours' as t_start \gset
select now() - interval '1 hour' as t_end \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'a', :'v1', 'done', :'t_start'::timestamptz, :'t_end'::timestamptz, 'githurai-kencom', 'arrived',
        core.operating_day(:'t_start'::timestamptz))
returning id as trip1 \gset
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time)
values (:'v1', :'a', :'t_start'::timestamptz), (:'v2', :'a', now());

select is((select count(*) from payments.inbox), 0::bigint, 'the inbox starts empty');
select ok(payments.inbox_append('daraja_c2b', decode('7b2267617262616765223a747275657d', 'hex'), '{"x-source": "safaricom"}', '1.2.3.4') > 0,
          'a body nobody can parse is still accepted, because nothing is judged at the door');
select tap.throws_hint('select payments.inbox_append(''carrier_pigeon'', ''\x01''::bytea)',
                       'RD400', 'source_invalid', 'an unknown source is refused');
select tap.throws_hint('select payments.inbox_append(''daraja_c2b'', ''''::bytea)',
                       'RD400', 'raw_too_large', 'an empty body is refused');
select throws_ok('update payments.inbox set raw = ''\x02''::bytea where id = (select min(id) from payments.inbox)',
                 'RD403', null, 'the raw body is evidence and cannot be rewritten');

select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGH1"}', 'UTF8'), '{}', '1.2.3.4') as in1 \gset
select payments.inbox_mark_parsed(:'in1', 'QGH1', format('{"amount_cents": 15000, "trans_time": "%s", "shortcode": "174379", "payer_masked": "2547***333"}', :'t_start'::timestamptz + interval '10 minutes')::jsonb);
select is((select status from payments.inbox where id = :'in1'), 'parsed', 'a parsed row is marked parsed');
select tap.throws_hint(format('select payments.inbox_mark_parsed(%L, %L, %L)', :'in1', 'QGH1', '{"amount_cents": 1, "trans_time": "2026-10-17T00:00:00Z"}'),
                       'RD409', 'inbox_state', 'a verdict cannot be overwritten');
select tap.throws_hint(format('select payments.inbox_mark_unparseable(%L, %L)', 999999, 'nope'),
                       'RD404', 'inbox_not_found', 'an unknown inbox row is not found');
select tap.throws_hint('select * from payments.job_process_inbox(100, interval ''5 minutes'')',
                       'RD400', 'settle_invalid', 'a settle interval shorter than the stage window is refused');

select is((select pending from payments.job_process_inbox(100)), 1, 'a payment for a known vehicle is accepted as pending');
select is((select state from payments.payments where trans_id = 'QGH1'), 'pending', 'and waits while the engine is behind it');
select is((select taken_cents from trips.trips where id = :'trip1'), null::integer, 'so no trip carries it yet');
update trips.engine_states set cursor_time = now() where vehicle_id = :'v1';
select is((select matched from payments.job_process_inbox(100)), 1, 'once the engine is past it the payment is matched');
select is((select state from payments.payments where trans_id = 'QGH1'), 'matched', 'and matched to a trip');
select is((select taken_cents from trips.trips where id = :'trip1'), 15000, 'the trip now carries the fare');
select is((select trip_id from payments.payments where trans_id = 'QGH1'), :'trip1'::uuid, 'pointing at that trip');

select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGH1"}', 'UTF8')) as in2 \gset
select payments.inbox_mark_parsed(:'in2', 'QGH1', format('{"amount_cents": 15000, "trans_time": "%s", "shortcode": "174379"}', :'t_start'::timestamptz + interval '10 minutes')::jsonb);
select is((select duplicates from payments.job_process_inbox(100)), 1, 'a retried confirmation is a duplicate');
select is((select count(*) from payments.payments where trans_id = 'QGH1'), 1::bigint, 'and never a second payment');
select is((select taken_cents from trips.trips where id = :'trip1'), 15000, 'so the fare is not counted twice');

select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGH2"}', 'UTF8')) as in3 \gset
select payments.inbox_mark_parsed(:'in3', 'QGH2', format('{"amount_cents": 9000, "trans_time": "%s", "shortcode": "999999"}', :'t_start'::timestamptz)::jsonb);
select is((select unmatched from payments.job_process_inbox(100)), 1, 'money for an unknown shortcode is unmatched');
select is((select tenant_id from payments.payments where trans_id = 'QGH2'), null, 'and belongs to no tenant yet');
select is((select count(*) from payments.unmatched_list(:'finance')), 1::bigint, 'staff can see it');

select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGH3"}', 'UTF8')) as in4 \gset
select payments.inbox_mark_parsed(:'in4', 'QGH3', format('{"amount_cents": 0, "trans_time": "%s", "shortcode": "174379"}', :'t_start'::timestamptz)::jsonb);
select is((select rejected from payments.job_process_inbox(100)), 1, 'a zero amount is rejected, not matched');

select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGH4"}', 'UTF8')) as in5 \gset
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'till', '555444');
select payments.inbox_mark_parsed(:'in5', 'QGH4', format('{"amount_cents": 12000, "trans_time": "%s", "shortcode": "174379"}', :'t_start'::timestamptz + interval '20 minutes')::jsonb);
select payments.job_process_inbox(100);
select is((select vehicle_id from payments.payments where trans_id = 'QGH4'), :'v1'::uuid,
          'a payment resolves against the till that was in force at its own time, not the one in force now');

select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGH5"}', 'UTF8')) as in6 \gset
select payments.inbox_mark_parsed(:'in6', 'QGH5', format('{"amount_cents": 7000, "trans_time": "%s", "shortcode": "400200", "account_ref": " kda002a "}', :'t_start'::timestamptz)::jsonb);
select payments.job_process_inbox(100);
select is((select vehicle_id from payments.payments where trans_id = 'QGH5'), :'v2'::uuid,
          'a paybill resolves on the account reference, trimmed and case-insensitively');
select is((select state from payments.payments where trans_id = 'QGH5'), 'unmatched',
          'and with the engine past it and no trip around it, the payment is unmatched');

-- A tracker that never reported: the payment cannot wait for ever.
select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGS3"}', 'UTF8')) as in7 \gset
select payments.inbox_mark_parsed(:'in7', 'QGS3', format('{"amount_cents": 5000, "trans_time": "%s", "shortcode": "600100"}', now() - interval '25 hours')::jsonb);
select payments.job_process_inbox(100);
select is((select state || ': ' || reason from payments.payments where trans_id = 'QGS3'), 'unmatched: no trip data for that time',
          'a payment still pending a day later goes to the hand-assignment list');

-- The tracker's data comes after its fares expired: each is placed once the engine is past it, and only once.
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 009A', null)).id as v9 \gset
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v9', 'till', '600200');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days' where vehicle_id = :'v9';
select payments.inbox_mark_parsed(
           payments.inbox_append('daraja_c2b', convert_to(format('{"TransID":"%s"}', f.trans_id), 'UTF8')), f.trans_id,
           format('{"amount_cents": %s, "trans_time": "%s", "shortcode": "600200"}', f.amount, now() - f.ago)::jsonb)
from (values ('QGE1', 4000, interval '30 hours'), ('QGE2', 3000, interval '28 hours'),
             ('QGE3', 2000, interval '26 hours'), ('QGE4', 1000, interval '29 hours')) f(trans_id, amount, ago);
select is((select row(pending, unmatched)::text from payments.job_process_inbox(100)), row(4, 4)::text,
          'with no engine run, all four expire');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, start_zone, close_reason, operating_day)
values (:'a', :'v9', 'done', now() - interval '30 hours 10 minutes', now() - interval '28 hours 50 minutes', 'Kencom',
        'arrived', core.operating_day(now() - interval '30 hours'))
returning id as trip_e \gset
select payments.assign_unmatched(:'owner_a', :'a', (select id from payments.payments where trans_id = 'QGE4'),
                                 :'trip_e', 'driver said');
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time) values (:'v9', :'a', now() - interval '25 hours 30 minutes');
select is((select row(matched, unmatched)::text from payments.job_process_inbox(100)), row(1, 0)::text,
          'once the engine is past them, the fare a trip covers is matched and the other counted no more');
select is((select array_agg(row(trans_id, state, trip_id, reason)::text order by trans_id) from payments.payments
           where trans_id like 'QGE%'),
          array[row('QGE1', 'matched', :'trip_e'::uuid, null::text)::text,
                row('QGE2', 'unmatched', null::uuid, 'no trip around that time')::text,
                row('QGE3', 'unmatched', null::uuid, 'no trip data for that time')::text,
                row('QGE4', 'assigned', :'trip_e'::uuid, 'driver said')::text],
          'one matched, one with no trip around it, one the engine is not p_settle past yet, the hand-assigned one left');
select is((select taken_cents from trips.trips where id = :'trip_e'), 5000, 'the trip takes the fare once, beside the assigned one');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, start_zone, close_reason, operating_day)
values (:'a', :'v9', 'done', now() - interval '28 hours 10 minutes', now() - interval '25 hours 50 minutes', 'Kencom',
        'arrived', core.operating_day(now() - interval '28 hours'))
returning id as trip_f \gset
update trips.engine_states set cursor_time = now() - interval '25 hours 15 minutes' where vehicle_id = :'v9';
select is((select row(matched, unmatched)::text from payments.job_process_inbox(100)), row(1, 0)::text,
          'with the engine exactly p_settle past the last one, it is matched');
select is((select array_agg(row(trans_id, state, trip_id)::text order by trans_id) from payments.payments
           where trans_id in ('QGE2', 'QGE3')),
          array[row('QGE2', 'unmatched', null::uuid)::text, row('QGE3', 'matched', :'trip_f'::uuid)::text],
          'and a fare the data showed no trip around is never taken again by the matcher');

-- The stage fare and the closing-dwell fare: both arrive before the engine has written the trip they pay for.
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time) values (:'v3', :'a', now() - interval '120 minutes');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, start_zone, operating_day)
values (:'a', :'v3', 'live', now() - interval '110 minutes', null, 'githurai-live', 'Githurai Stage',
        core.operating_day(now() - interval '110 minutes'))
returning id as trip4 \gset
select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGS1"}', 'UTF8')) as in8 \gset
select payments.inbox_mark_parsed(:'in8', 'QGS1', format('{"amount_cents": 8000, "trans_time": "%s", "shortcode": "600100"}', now() - interval '115 minutes')::jsonb);
select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGS2"}', 'UTF8')) as in9 \gset
select payments.inbox_mark_parsed(:'in9', 'QGS2', format('{"amount_cents": 6000, "trans_time": "%s", "shortcode": "600100"}', now() - interval '88 minutes')::jsonb);
select is((select pending from payments.job_process_inbox(100)), 2, 'both fares wait while the engine is behind them');
select is((select state from payments.payments where trans_id = 'QGS2'), 'pending',
          'even the one a still-live trip would contain, because that trip may yet end before it');
update trips.trips set status = 'done', ended_at = now() - interval '90 minutes', route_key = 'githurai-kencom',
                       close_reason = 'arrived'
where id = :'trip4';
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, start_zone, close_reason, operating_day)
values (:'a', :'v3', 'done', now() - interval '85 minutes', now() - interval '65 minutes', 'kencom-githurai', 'Kencom',
        'arrived', core.operating_day(now() - interval '85 minutes'))
returning id as trip5 \gset
update trips.engine_states set cursor_time = now() where vehicle_id = :'v3';
select is((select matched from payments.job_process_inbox(100)), 2, 'with the engine past both, both are matched');
select is((select trip_id from payments.payments where trans_id = 'QGS1'), :'trip4'::uuid,
          'the fare paid at the stage lands on the trip it paid for');
select is((select trip_id from payments.payments where trans_id = 'QGS2'), :'trip5'::uuid,
          'the fare taken in the closing dwell lands on the next run, not the previous one');
select is((select taken_cents from trips.trips where id = :'trip4'), 8000, 'and each trip carries its own fare');

select (select id from payments.payments where trans_id = 'QGH2') as unmatched_id \gset
select tap.throws_hint(format('select * from payments.assign_unmatched(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'unmatched_id', :'trip1', 'customer called'),
                       'RD404', 'payment_not_found', 'a payment of no tenant is not assignable by the owner');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'a', :'v2', 'done', now() - interval '20 hours', now() - interval '19 hours', 'ngong-town', 'arrived',
        core.operating_day(now() - interval '20 hours'))
returning id as trip2 \gset
select (select id from payments.payments where trans_id = 'QGH5') as p5 \gset
select tap.throws_hint(format('select * from payments.assign_unmatched(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'p5', :'trip2', 'customer called'),
                       'RD409', 'payment_time_outside_trip', 'a payment cannot be attached to a trip it could not belong to');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'a', :'v2', 'done', :'t_start'::timestamptz - interval '5 minutes', :'t_end'::timestamptz, 'ngong-town', 'arrived',
        core.operating_day(:'t_start'::timestamptz))
returning id as trip3 \gset

-- A manager scoped to KDA 001A never reaches unmatched money, not even their own plate's (user decision 2026-10-23).
insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id, state, reason)
values (:'a', 'QGU1', 'daraja_c2b', 2500, now() - interval '30 hours', core.operating_day(now() - interval '30 hours'),
        :'v1', 'unmatched', 'no trip found')
returning id as u1 \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'a', :'v1', 'done', now() - interval '30 hours 10 minutes', now() - interval '29 hours 30 minutes',
        'githurai-kencom', 'arrived', core.operating_day(now() - interval '30 hours 10 minutes'))
returning id as trip6 \gset
select ok(exists(select 1 from payments.unmatched_list(:'owner_a', :'a') u where u.id = :'p5'),
          'the owner sees every plate''s unmatched money');
select tap.throws_hint(format('select * from payments.unmatched_list(%L, %L)', :'scoped_a', :'a'),
                       'RD403', 'permission_denied', 'a scoped manager cannot list unmatched money');
select tap.throws_hint(format('select * from payments.assign_unmatched(%L, %L, %L, %L, %L)', :'scoped_a', :'a', :'u1', :'trip6', 'mine'),
                       'RD403', 'permission_denied', 'nor assign their own plate''s fare to their own plate''s trip');
select tap.throws_hint(format('select * from payments.assign_unmatched(%L, %L, %L, %L, %L)', :'scoped_a', :'a', :'p5', :'trip3', 'mine'),
                       'RD403', 'permission_denied', 'and another plate''s fare gets the same answer, so nothing is probed');
select tap.throws_hint(format('select * from payments.assign_unmatched(%L, %L, %L, %L, %L)', :'scoped_a', :'a', gen_random_uuid(), gen_random_uuid(), 'mine'),
                       'RD403', 'permission_denied', 'as does a payment that does not exist');
select is((payments.assign_unmatched(:'owner_a', :'a', :'u1', :'trip6', 'conductor confirmed')).state, 'assigned',
          'the owner assigns it instead');

select is((payments.assign_unmatched(:'owner_a', :'a', :'p5', :'trip3', 'conductor confirmed by phone')).state, 'assigned',
          'a payment attached by hand is assigned, never matched');
select is((select taken_cents from trips.trips where id = :'trip3'), 7000, 'and the trip carries it');
select tap.throws_hint(format('select * from payments.assign_unmatched(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'p5', :'trip3', 'again'),
                       'RD409', 'payment_state', 'assigning twice is refused');

select tap.throws_hint(format('select * from payments.mark_reversed(%L, %L, %L)', :'owner_a', :'p5', 'customer disputed'),
                       'RD403', 'not_staff', 'an owner cannot reverse a payment');
select is((payments.mark_reversed(:'finance', :'p5', 'Safaricom reversal B2C1')).state, 'reversed',
          'finance can record a reversal');
select is((select taken_cents from trips.trips where id = :'trip3'), 0, 'and the money leaves the trip');

select core.operating_day(:'t_start'::timestamptz) as cash_day \gset
select is((select count(*) from payments.cash_handin_get(:'owner_a', :'a', :'v1', :'cash_day')), 0::bigint,
          'no hand-in is recorded yet, so a first one states no version');
select is((payments.cash_handin_set(:'owner_a', :'a', :'v1', :'cash_day', 30000, 'evening handover', null)).version, 1,
          'the first hand-in is version 1');
select tap.throws_hint(format('select * from payments.cash_handin_set(%L, %L, %L, %L, 31000, null, null)', :'owner_a', :'a', :'v1', :'cash_day'),
                       'RD409', 'cash_handin_version', 'a second first hand-in is refused, so whoever saw none cannot overwrite it');
select is((payments.cash_handin_set(:'owner_a', :'a', :'v1', :'cash_day', 32000, 'recount', 1)).amount_cents,
          32000, 'a correction stating the version it read replaces the figure');
select is((select (meta ->> 'note_was') || '/' || (meta ->> 'note') from audit.log
           where what = 'payments.cash_handin_set' order by id desc limit 1),
          'evening handover/recount', 'the audit row keeps the old note and the new one');
select tap.throws_hint(format('select * from payments.cash_handin_set(%L, %L, %L, %L, 33000, %L, 1)', :'owner_a', :'a', :'v1', :'cash_day', 'late'),
                       'RD409', 'cash_handin_version', 'a correction from a stale read is refused rather than overwriting');
select is((select version || '/' || note from payments.cash_handin_get(:'member_a', :'a', :'v1', :'cash_day')), '2/recount',
          'the read returns the figure and the version a correction must state');
select throws_ok(format('select payments.cash_handin_set(%L, %L, %L, %L, 32000)', :'owner_a', :'a', :'v1', :'cash_day'), '42883', null,
                 'leaving out the note and the version is not a call that exists, so the note is never cleared by omission');
select tap.throws_hint(format('select * from payments.cash_handin_get(%L, %L, %L, %L)', :'member_a', :'a', :'v2', :'cash_day'),
                       'RD404', 'vehicle_not_found', 'another plate''s hand-in is not found to a scoped member');
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.throws_hint(format('select * from payments.cash_handin_get(%L, %L, %L, %L)', :'owner_b', :'b', :'v1', :'cash_day'),
                       'RD404', 'vehicle_not_found', 'nor is another tenant''s');
select tap.throws_hint(format('select * from payments.cash_handin_set(%L, %L, %L, %L, 99999999, null, null)', :'owner_a', :'a', :'v1', core.operating_day(now())),
                       'RD400', 'amount_invalid', 'an absurd cash amount is refused');

update trips.trips set expected_cents = 20000 where id = :'trip1';
select is((select mpesa_cents from payments.hesabu(:'owner_a', :'a', core.operating_day(:'t_start'::timestamptz)) h where h.plate = 'KDA 001A'),
          27000::bigint, 'hesabu counts matched M-Pesa money for the vehicle');
select is((select variance_cents from payments.hesabu(:'owner_a', :'a', core.operating_day(:'t_start'::timestamptz)) h where h.plate = 'KDA 001A'),
          39000::bigint, 'and the variance is M-Pesa plus cash less what was expected');
select is((select count(*) from payments.hesabu(:'member_a', :'a', core.operating_day(:'t_start'::timestamptz))), 1::bigint,
          'a scoped member sees only their vehicle');
select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGS4"}', 'UTF8')) as in10 \gset
select payments.inbox_mark_parsed(:'in10', 'QGS4', format('{"amount_cents": 4000, "trans_time": "%s", "shortcode": "600100"}', now() - interval '1 minute')::jsonb);
select payments.job_process_inbox(100);
select is((select state from payments.payments where trans_id = 'QGS4'), 'pending', 'a fare from a minute ago is pending');
select is((select mpesa_cents from payments.hesabu(:'owner_a', :'a', core.operating_day(now() - interval '1 minute')) h where h.plate = 'KDA 003A'),
          (4000 + case when core.operating_day(now() - interval '85 minutes') = core.operating_day(now() - interval '1 minute') then 6000 else 0 end
                + case when core.operating_day(now() - interval '110 minutes') = core.operating_day(now() - interval '1 minute') then 8000 else 0 end)::bigint,
          'and already the vehicle''s money on the day''s reckoning, matched fares on their trips'' days');
select is((select trips from payments.hesabu(:'owner_a', :'a', core.operating_day(now() - interval '110 minutes')) h where h.plate = 'KDA 003A'),
          case when core.operating_day(now() - interval '110 minutes') = core.operating_day(now() - interval '85 minutes') then 2 else 1 end,
          'the reckoning counts paid runs through the same rule as expected takings');

select is((select array_agg(i.name) from payments.job_invariants(core.operating_day(:'t_start'::timestamptz)) i),
          array['inbox_accounted', 'trans_ids_match', 'trip_totals', 'vehicle_day_totals', 'inbox_stuck',
                'pending_overdue'],
          'the day has its invariants, by the names the worker exports as the gauge''s labels');
select is((select ok from payments.job_invariants(core.operating_day(now())) i where i.name = 'inbox_accounted'),
          false, 'a body left without a verdict is reported on the day it arrived');
select payments.inbox_mark_unparseable((select min(id) from payments.inbox), 'not a confirmation');
select is((select ok from payments.job_invariants(core.operating_day(now())) i where i.name = 'inbox_accounted'),
          true, 'every inbox row of the day reached a verdict');
select is((select ok from payments.job_invariants(core.operating_day(:'t_start'::timestamptz)) i where i.name = 'trip_totals'),
          true, 'and every trip total matches its payments');

select is((select mpesa_cents from payments.hesabu(:'owner_a', :'a', core.operating_day(now() - interval '25 hours')) h
           where h.plate = 'KDA 003A'),
          (5000 + case when core.operating_day(now() - interval '85 minutes') = core.operating_day(now() - interval '25 hours') then 6000 else 0 end
                + case when core.operating_day(now() - interval '110 minutes') = core.operating_day(now() - interval '25 hours') then 8000 else 0 end)::bigint,
          'a fare no trip was found for stays the vehicle''s money, so a dead tracker cannot take it off the reckoning');

select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 004A', null)).id as v4 \gset
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v4', 'till', '700700');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days' where vehicle_id = :'v4';
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time) values (:'v4', :'a', now());
select start_at as boundary from core.operating_day_bounds(core.operating_day(now()) - 1) \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'a', :'v4', 'done', :'boundary'::timestamptz - interval '30 minutes', :'boundary'::timestamptz + interval '30 minutes',
        'githurai-kencom', 'arrived', core.operating_day(:'boundary'::timestamptz - interval '30 minutes'));
select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGB1"}', 'UTF8')) as in11 \gset
select payments.inbox_mark_parsed(:'in11', 'QGB1', format('{"amount_cents": 10000, "trans_time": "%s", "shortcode": "700700"}',
                                                          :'boundary'::timestamptz + interval '10 minutes')::jsonb);
select is((select matched from payments.job_process_inbox(100)), 1, 'a fare paid after 03:00 on a trip that began before it is matched');
select is((select mpesa_cents || '/' || trips from payments.hesabu(:'owner_a', :'a', core.operating_day(:'boundary'::timestamptz - interval '30 minutes')) h
           where h.plate = 'KDA 004A'),
          '10000/1', 'and counts on the trip''s day, beside the trip it paid for');
select is((select mpesa_cents from payments.hesabu(:'owner_a', :'a', core.operating_day(:'boundary'::timestamptz + interval '10 minutes')) h
           where h.plate = 'KDA 004A'),
          0::bigint, 'not on the next day, so neither day shows money that is not there');

insert into payments.inbox(source, raw, received_at) values ('daraja_c2b', convert_to('{}', 'UTF8'), now() - interval '20 minutes')
returning id as old_in \gset
select is((select ok from payments.job_invariants() i where i.name = 'inbox_stuck'), false,
          'a body waiting more than 15 minutes for a verdict is reported as stuck, whatever the day');
select payments.inbox_mark_unparseable(:'old_in', 'not a confirmation');
select is((select ok from payments.job_invariants() i where i.name = 'inbox_stuck'), true, 'and clears once it has one');

insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id, state)
values (:'a', 'QGO1', 'daraja_c2b', 3000, now() - interval '26 hours', core.operating_day(now() - interval '26 hours'), :'v4', 'pending');
select is((select ok from payments.job_invariants() i where i.name = 'pending_overdue'), false,
          'a payment pending past the matcher''s day means the matcher is not running');
select payments.job_process_inbox(100);
select is((select ok from payments.job_invariants() i where i.name = 'pending_overdue'), true,
          'and clears once the matcher has judged it');

-- The stage window is the worker's to set, inside bounds, and a person may place what the widest one would.
select tap.throws_hint('select * from payments.job_process_inbox(100, interval ''45 minutes'', interval ''0 minutes'')',
                       'RD400', 'stage_invalid', 'a stage window under a minute is refused');
select tap.throws_hint('select * from payments.job_process_inbox(100, interval ''6 hours'', interval ''3 hours'')',
                       'RD400', 'stage_invalid', 'a stage window over payments.stage_window_max() is refused');
select tap.throws_hint('select * from payments.job_process_inbox(100, interval ''45 minutes'', interval ''1 hour'')',
                       'RD400', 'settle_invalid', 'the settle interval cannot be shorter than the stage window');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 005A', null)).id as v5 \gset
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v5', 'till', '800800');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days' where vehicle_id = :'v5';
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time) values (:'v5', :'a', now());
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, start_zone, close_reason, operating_day)
values (:'a', :'v5', 'done', now() - interval '3 hours', now() - interval '150 minutes', 'githurai-kencom', 'Githurai Stage',
        'arrived', core.operating_day(now() - interval '3 hours'))
returning id as trip7 \gset
select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGD1"}', 'UTF8')) as in12 \gset
select payments.inbox_mark_parsed(:'in12', 'QGD1', format('{"amount_cents": 5500, "trans_time": "%s", "shortcode": "800800"}',
                                                          now() - interval '230 minutes')::jsonb);
select payments.job_process_inbox(100);
select is((select state from payments.payments where trans_id = 'QGD1'), 'unmatched',
          'a fare paid 50 minutes before departure is outside the default 30-minute stage window');
select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QGD2"}', 'UTF8')) as in13 \gset
select payments.inbox_mark_parsed(:'in13', 'QGD2', format('{"amount_cents": 5500, "trans_time": "%s", "shortcode": "800800"}',
                                                          now() - interval '225 minutes')::jsonb);
select is((select matched from payments.job_process_inbox(100, interval '1 hour', interval '1 hour')), 1,
          'and inside a one-hour window the same kind of fare is placed');
select is((payments.assign_unmatched(:'owner_a', :'a', (select id from payments.payments where trans_id = 'QGD1'), :'trip7',
                                     'filled up at the stage')).trip_id, :'trip7'::uuid,
          'a person may attach a fare paid that long before the trip it belongs to');

insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id, state, reason)
values (:'a', 'QGX1', 'daraja_c2b', 1500, :'t_start'::timestamptz, core.operating_day(:'t_start'::timestamptz),
        :'v4', 'unmatched', 'no trip found')
returning id as x1 \gset
select payments.assign_unmatched(:'owner_a', :'a', :'x1', :'trip3', 'paid to the wrong till');
select is((select (meta ->> 'vehicle_was') || '/' || (meta ->> 'vehicle_id') from audit.log
           where what = 'payments.assigned' order by id desc limit 1),
          :'v4' || '/' || :'v2', 'a fare moved onto another plate''s trip keeps, in the audit row, the plate it reached');

select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 006A', null)).id as v6 \gset
select start_at + interval '2 hours' as d6_at, core.operating_day(start_at) as d6
from core.operating_day_bounds(core.operating_day(now()) - 3) \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day,
                        expected_cents)
values (:'a', :'v6', 'done', :'d6_at'::timestamptz, :'d6_at'::timestamptz + interval '40 minutes', 'githurai-kencom',
        'arrived', :'d6', 12000);
select payments.cash_handin_set(:'owner_a', :'a', :'v6', :'d6'::date - 1, 9000, null, null);
create function pg_temp.reckoning(p_actor uuid, p_tenant uuid, p_day date) returns text
language sql as $$
    select concat_ws('/', h.trips, h.expected_cents, h.mpesa_cents, h.cash_cents, h.variance_cents)
    from payments.hesabu(p_actor, p_tenant, p_day) h where h.plate = 'KDA 006A'
$$;
select is(pg_temp.reckoning(:'owner_a', :'a', :'d6'), '1/12000/0/0/-12000', 'a working vehicle''s day has its reckoning');
select fleet.vehicle_set_status(:'owner_a', :'a', :'v6', 'retired');
select is(pg_temp.reckoning(:'owner_a', :'a', :'d6'), '1/12000/0/0/-12000',
          'and keeps it, figure for figure, once the vehicle is retired, on a day with only a paid run');
select is(pg_temp.reckoning(:'owner_a', :'a', :'d6'::date - 1), '0/0/0/9000/9000',
          'as on a day with only a hand-in');
select is((select count(*) from payments.hesabu(:'owner_a', :'a', :'d6'::date - 2) h where h.plate = 'KDA 006A'),
          0::bigint, 'while a day it had nothing no longer lists it');

create function pg_temp.plates(p_actor uuid, p_tenant uuid, p_day date, p_limit integer default null,
                               p_offset integer default 0, p_q text default null) returns text
language sql as $$
    select coalesce(string_agg(t.plate, ',' order by t.ordinality), '')
    from payments.hesabu(p_actor, p_tenant, p_day, p_limit, p_offset, p_q) with ordinality t
$$;
select is(pg_temp.plates(:'owner_a', :'a', :'d6', 2), 'KDA 001A,KDA 002A', 'a limit takes the reckoning''s first page, by plate');
select is(pg_temp.plates(:'owner_a', :'a', :'d6', 1, 1), 'KDA 002A', 'and an offset reaches a later one');
select is(pg_temp.plates(:'owner_a', :'a', :'d6', null, 0, ' kda002 '), 'KDA 002A', 'q finds any part of the plate, any case, spaces ignored');
select is(pg_temp.plates(:'owner_a', :'a', :'d6', null, 0, '%'), '', 'and a % in it matches only itself');
select is(payments.hesabu_count(:'owner_a', :'a', :'d6'), (select count(*) from payments.hesabu(:'owner_a', :'a', :'d6')),
          'the count agrees with the whole reckoning');
select is(payments.hesabu_count(:'owner_a', :'a', :'d6', 'kda 002'), 1::bigint, 'and takes the same search');
select is(payments.hesabu_count(:'member_a', :'a', :'d6'), 1::bigint, 'a member limited to one vehicle counts one');
select is(pg_temp.plates(:'member_a', :'a', :'d6', null, 0, 'kda002'), '', 'and cannot search their way past it');
select tap.throws_hint(format('select payments.hesabu_count(%L, %L, %L)', :'owner_b', :'a', :'d6'), 'RD403', 'not_a_member', 'a stranger gets no count');
select tap.throws_hint(format('select * from payments.hesabu(%L, %L, %L, 10, -1)', :'owner_a', :'a', :'d6'), 'RD400', 'filter_invalid', 'a negative offset is refused');
select tap.throws_hint(format('select * from payments.hesabu(%L, %L, %L, 10, 0, %L)', :'owner_a', :'a', :'d6', repeat('A', 33)), 'RD400', 'filter_invalid', 'as is a search over 32 characters');

update payments.payments set account_ref = 'Stage 5 %' where trans_id = 'QGH2';
select is(payments.unmatched_count(:'finance'), (select count(*) from payments.unmatched_list(:'finance', null, 500)),
          'the unmatched count agrees with the list');
select is((select count(*) from payments.unmatched_list(:'finance', null, 500, 1)), payments.unmatched_count(:'finance') - 1,
          'and an offset skips rows');
select is((select trans_id from payments.unmatched_list(:'finance', null, 10, 0, 'qgh2')), 'QGH2', 'a search finds the M-Pesa code, any case');
select is((select trans_id from payments.unmatched_list(:'finance', null, 10, 0, ' stage5 ')), 'QGH2', 'or the account reference, spaces ignored');
select is(payments.unmatched_count(:'finance', null, '%'), 1::bigint, 'a % matches only itself');
select tap.throws_hint(format('select payments.unmatched_count(%L, %L)', :'scoped_a', :'a'), 'RD403', 'permission_denied', 'a scoped manager gets no count of unmatched money');
select tap.throws_hint(format('select * from payments.unmatched_list(%L, null, 10, -1)', :'finance'), 'RD400', 'filter_invalid', 'a negative offset is refused');

select * from finish();
