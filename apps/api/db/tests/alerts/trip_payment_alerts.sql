-- alerts.job_trip_payment_alerts: which trips are considered, the missing payment target, the three reasons to
-- wait, the two judgements, one notification per kind per vehicle per operating day, the ratio, idempotency across
-- runs, every error code and the wrong role.
select plan(34);

select tap.mk_tenant('Rules A') as a \gset
select tap.mk_tenant('Rules B') as b \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner', :'a', 'KDA 101A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDA 102A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner', :'a', 'KDA 103A', null)).id as v3 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDB 101B', null)).id as vb \gset
select fleet.vehicle_set_payment_target(:'owner', :'a', :'v1', 'till', '174379');
select fleet.vehicle_set_payment_target(:'owner', :'a', :'v3', 'till', '600100');
select fleet.vehicle_set_payment_target(:'owner_b', :'b', :'vb', 'till', '700100');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days';
update tenancy.tenants set status = 'suspended' where id = :'b';

create temp table t(name text primary key, id uuid);
create function pg_temp.trip(p_name text, p_tenant uuid, p_vehicle uuid, p_ago interval, p_reason text,
                             p_taken integer default null, p_expected integer default null) returns uuid
language sql as $$
    with made as (
        insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason,
                                operating_day, taken_cents, expected_cents)
        values (p_tenant, p_vehicle, 'done', now() - p_ago - interval '50 minutes', now() - p_ago, 'stage-town',
                p_reason, date '2026-10-20', p_taken, p_expected)
        returning id)
    insert into t select p_name, m.id from made m returning id
$$;
select pg_temp.trip('t1', :'a', :'v1', '120 minutes', 'arrived') as t1 \gset
select pg_temp.trip('t1b', :'a', :'v1', '100 minutes', 'arrived') as t1b \gset
select pg_temp.trip('t2', :'a', :'v1', '125 minutes', 'short_turn', 1000, 5000) as t2 \gset
select pg_temp.trip('t3', :'a', :'v1', '130 minutes', 'arrived', 4000, 5000) as t3 \gset
select pg_temp.trip('t4', :'a', :'v2', '120 minutes', 'arrived');
select pg_temp.trip('t5', :'a', :'v1', '135 minutes', 'long_stop');
select pg_temp.trip('t6', :'a', :'v1', '10 minutes', 'arrived');
select pg_temp.trip('t7', :'a', :'v1', '20 hours', 'arrived');
select pg_temp.trip('t8', :'a', :'v3', '120 minutes', 'arrived') as t8 \gset
select pg_temp.trip('tb', :'b', :'vb', '120 minutes', 'arrived');
insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id, state)
values (:'a', 'PEND1', 'daraja_c2b', 5000, now() - interval '150 minutes', date '2026-10-20', :'v3', 'pending');
insert into payments.inbox(source, raw, received_at, status)
values ('daraja_c2b', '\x01'::bytea, now() - interval '3 hours', 'accepted');

select is((select count(*) from t), 10::bigint, 'ten trips are set up');
set role rada_worker;
select tap.throws_hint('select * from alerts.job_trip_payment_alerts(''1 minute'')', 'RD400', 'window_invalid',
                       'a grace under 5 minutes is refused');
select tap.throws_hint('select * from alerts.job_trip_payment_alerts(''30 minutes'', ''30 minutes'')', 'RD400',
                       'window_invalid', 'a lookback no longer than the grace is refused');
select tap.throws_hint('select * from alerts.job_trip_payment_alerts(''30 minutes'', ''3 days'')', 'RD400',
                       'window_invalid', 'a lookback over 48 hours is refused');
select tap.throws_hint('select * from alerts.job_trip_payment_alerts(p_low_ratio => 0.95)', 'RD400', 'ratio_invalid',
                       'a ratio over 0.9 is refused');

select is((select row(no_payment, low_payment, target_missing, waiting)::text
           from alerts.job_trip_payment_alerts()), '(0,0,1,5)',
          'with no inbox row after the grace there is no proof money could arrive: every judgeable trip waits');
reset role;
select is((select row(kind, severity, vehicle_id, occurrences)::text from alerts.alerts
           where dedupe_key = 'payment_target_missing:' || :'v2' || ':never'),
          format('(payment_target_missing,info,%s,1)', :'v2'), 'a vehicle with no payment target gets one alert');

insert into payments.inbox(source, raw, received_at, status)
values ('daraja_c2b', '\x04'::bytea, now() - interval '150 minutes', 'new')
returning id as down1 \gset
insert into payments.inbox(source, raw, status) values ('daraja_c2b', '\x05'::bytea, 'new')
returning id as down2 \gset
set role rada_worker;
select is((select row(no_payment, low_payment, target_missing, waiting)::text
           from alerts.job_trip_payment_alerts()), '(0,0,1,5)',
          'rows keep arriving but none since the stuck one has a verdict: the parser may be down, so every trip waits');
reset role;
select payments.inbox_mark_unparseable(:'down1', 'garbled');
select payments.inbox_mark_unparseable(:'down2', 'garbled');
insert into payments.inbox(source, raw, status) values ('daraja_c2b', '\x02'::bytea, 'accepted');
set role rada_worker;
select is((select row(no_payment, low_payment, target_missing, waiting)::text
           from alerts.job_trip_payment_alerts()), '(2,1,1,1)',
          'once the callback path is proven alive the trips are judged; the vehicle with a pending payment waits');
reset role;
select is((select row(severity, operating_day)::text from alerts.alerts where dedupe_key = 'no_payment:' || :'t1'),
          '(warning,2026-10-20)', 'no M-Pesa on a paid run is a warning on the trip''s operating day');
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key = 'no_payment:' || :'t1'), 1::bigint, 'the first of the day notifies the owner');
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key = 'no_payment:' || :'t1b'), 0::bigint,
          'the second no_payment for the vehicle that day is stored without a notification');
select is((select row(severity, (payload ->> 'taken_cents')::integer)::text from alerts.alerts
           where dedupe_key = 'low_payment:' || :'t2'), '(info,1000)', 'takings under half the expected are low');
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key = 'low_payment:' || :'t2'), 1::bigint, 'the first low_payment of the day notifies');
select is((select count(*) from alerts.alerts x join t on t.id = x.trip_id where t.name in ('t3', 't5', 't6', 't7', 'tb')),
          0::bigint, 'nothing for a well-paid trip, a long stop, a trip inside the grace, one past the lookback, or a suspended tenant');
select is((select count(*) from alerts.alerts where trip_id = :'t8'), 0::bigint, 'nor for the trip still waiting');

set role rada_worker;
select is((select row(no_payment, low_payment, target_missing, waiting)::text
           from alerts.job_trip_payment_alerts()), '(0,0,1,1)', 'a second run raises nothing again');
reset role;
select is((select occurrences from alerts.alerts where dedupe_key = 'payment_target_missing:' || :'v2' || ':never'), 1,
          'the missing target is not counted again');
select is((select count(*) from alerts.alerts where tenant_id = :'a'), 4::bigint, 'four alerts in all');

insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
values (:'a', :'v1', 'done', now() - interval '200 minutes', now() - interval '140 minutes', 'stage-town', 'arrived',
        date '2026-10-20')
returning id as t9 \gset
insert into payments.inbox(source, raw, received_at, status)
values ('daraja_c2b', '\x03'::bytea, now() - interval '150 minutes', 'new')
returning id as slow \gset
set role rada_worker;
select is((select row(no_payment, waiting)::text from alerts.job_trip_payment_alerts()), '(1,1)',
          'a row stuck past 15 minutes while newer rows have verdicts holds back nobody: one bad body cannot silence every tenant');
reset role;
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key = 'no_payment:' || :'t9'), 0::bigint, 'a third no_payment that day notifies nobody');
select payments.inbox_mark_unparseable(:'slow', 'garbled');
select pg_temp.trip('t10', :'a', :'v1', '35 minutes', 'arrived');
insert into payments.inbox(source, raw, received_at, status)
values ('daraja_c2b', '\x06'::bytea, now() - interval '10 minutes', 'new')
returning id as young \gset
set role rada_worker;
select is((select row(no_payment, waiting)::text from alerts.job_trip_payment_alerts()), '(0,2)',
          'a row still in flight holds back the trips whose cut is after it');
reset role;
select payments.inbox_mark_unparseable(:'young', 'garbled');
set role rada_worker;
select is((select row(no_payment, waiting)::text from alerts.job_trip_payment_alerts()), '(1,1)',
          'once it has its verdict the trip is judged');
reset role;

set role rada_worker;
select is((select low_payment from alerts.job_trip_payment_alerts(p_low_ratio => 0.9)), 1,
          'with a ratio of 0.9, takings of 4000 against 5000 are low');
reset role;
select ok(exists (select 1 from alerts.alerts where dedupe_key = 'low_payment:' || :'t3'), 'the well-paid trip under the stricter ratio');

update alerts.alerts set status = 'resolved', resolved_at = now(), resolved_by = :'owner'
where dedupe_key = 'payment_target_missing:' || :'v2' || ':never';
select pg_temp.trip('t11', :'a', :'v2', '60 minutes', 'arrived');
set role rada_worker;
select is((select target_missing from alerts.job_trip_payment_alerts()), 2,
          'both trips of the vehicle with no till are skipped and counted');
reset role;
select is((select count(*) from alerts.alerts where kind = 'payment_target_missing' and vehicle_id = :'v2'), 1::bigint,
          'a resolve during the same lapse holds: no second alert');
insert into fleet.vehicle_payment_targets(tenant_id, vehicle_id, kind, till, effective_from, effective_to, set_by)
values (:'a', :'v2', 'till', '174380', now() - interval '3 days', now() - interval '4 hours', :'owner')
returning id as lapsed \gset
set role rada_worker;
select alerts.job_trip_payment_alerts();
reset role;
select is((select row(status, occurrences, payload ->> 'lapsed_target_id')::text from alerts.alerts
           where dedupe_key = 'payment_target_missing:' || :'v2' || ':' || :'lapsed'),
          format('(open,1,%s)', :'lapsed'), 'a till that lapsed is a new episode, raised although the last one was resolved');
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key = 'payment_target_missing:' || :'v2' || ':' || :'lapsed'), 1::bigint,
          'the new episode notifies the owner');
set role rada_worker;
select alerts.job_trip_payment_alerts();
reset role;
select is((select count(*) from alerts.alerts where kind = 'payment_target_missing' and vehicle_id = :'v2'), 2::bigint,
          'another run in the same lapse raises nothing new');

select tap.mk_tenant('Rules C') as c \gset
select tap.mk_user('owner_user') as owner_c \gset
select tap.mk_member(:'c', :'owner_c', 'owner');
select (fleet.vehicle_create(:'owner_c', :'c', 'KDC 101C', null)).id as vc \gset
select fleet.vehicle_set_payment_target(:'owner_c', :'c', :'vc', 'till', '800100');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days' where vehicle_id = :'vc';
insert into fleet.zone_sets(tenant_id, status, version, published_at, origin)
values (:'c', 'published', 1, now() - interval '1 day', 'auto');
select pg_temp.trip('tc1', :'c', :'vc', '60 minutes', 'arrived') as tc1 \gset
select pg_temp.trip('tc2', :'c', :'vc', '65 minutes', 'short_turn', 1000, 5000) as tc2 \gset
set role rada_worker;
select is((select row(no_payment, low_payment)::text from alerts.job_trip_payment_alerts()), '(1,1)',
          'a tenant whose first automatic zones are a day old still gets its trips judged');
reset role;
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key in ('no_payment:' || :'tc1', 'low_payment:' || :'tc2')), 0::bigint,
          'inside the 3-day hold neither no_payment nor low_payment notifies anyone');
update fleet.zone_sets set published_at = published_at - interval '3 days' where tenant_id = :'c';
update alerts.alerts set raised_at = raised_at - interval '3 days', last_seen_at = last_seen_at - interval '3 days'
where tenant_id = :'c';
select pg_temp.trip('tc3', :'c', :'vc', '45 minutes', 'arrived') as tc3 \gset
set role rada_worker;
select alerts.job_trip_payment_alerts();
reset role;
select is((select count(*) from alerts.notifications n join alerts.alerts x on x.id = n.alert_id
           where x.dedupe_key = 'no_payment:' || :'tc3'), 1::bigint,
          'after the hold the first no_payment notifies, although a held one came earlier that operating day');
set role rada_api;
select throws_ok('select * from alerts.job_trip_payment_alerts()', '42501', null, 'the api cannot run the rule job');
reset role;

select * from finish();
