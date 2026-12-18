-- trips.vehicle_days, the per vehicle-day rollup of closed trips the reports read: every writer of trips.trips keeps
-- it equal to the day's closed trips summed (payments.job_invariants, vehicle_day_totals), a live trip never touches
-- it, a trip's tenant is part of its row's key, the stale-trip job and the expected-takings stamp each hold the
-- placing pass's lock, the check sees a row out of step, the paid runs' distance stays within the day's, and a
-- tenant reads only its own rows.
select plan(37);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611900') as imei1 \gset
select tap.mk_device(:'imei1', :'a', 'assigned', 'KDA 001A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'imei1');
update fleet.vehicle_devices set effective_from = now() - interval '3 days' where vehicle_id = :'v1';
select fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'till', '881100');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days' where vehicle_id = :'v1';
select core.operating_day(now()) - 1 as day \gset
select start_at + interval '6 hours' as t1 from core.operating_day_bounds(:'day'::date) \gset

create function pg_temp.vd(p_vehicle uuid, p_day date, p_tenant uuid default null) returns text language sql as $$
    select coalesce((select concat_ws('/', d.trips, d.paid_runs, d.expected_cents, d.distance_m, d.paid_distance_m,
                                       d.taken_cents)
                     from trips.vehicle_days d
                     where d.vehicle_id = p_vehicle and d.operating_day = p_day
                       and (p_tenant is null or d.tenant_id = p_tenant)), 'none')
$$;
create function pg_temp.in_step(p_day date) returns boolean language sql as $$
    select i.ok from payments.job_invariants(p_day) i where i.name = 'vehicle_day_totals'
$$;

select is((select count(*) from pg_trigger
           where tgrelid = 'trips.trips'::regclass and tgfoid = 'trips.vehicle_days_apply'::regproc and tgqual is not null),
          3::bigint, 'each of the three rollup triggers has a WHEN guard, so the engine''s live writes never call it');
select is(array(select r from unnest(array['arrived', 'short_turn', 'turned_back', 'long_stop', 'gap', 'stale']) r
                where trips.is_paid_run(r)),
          array['arrived', 'short_turn'],
          'the rollup counts these two paid reasons; a change to trips.is_paid_run needs a migration that rebuilds it');

insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day,
                        distance_m, expected_cents)
values (:'a', :'v2', 'done', :'t1'::timestamptz, :'t1'::timestamptz + interval '40 minutes', 'a-b', 'arrived', :'day',
        12000, 15000)
returning id as x1 \gset
select is(pg_temp.vd(:'v2', :'day'), '1/1/15000/12000/12000/0', 'a closed trip is added on insert');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, route_key, operating_day, distance_m, taken_cents)
values (:'a', :'v2', 'live', :'t1'::timestamptz + interval '1 hour', 'b-live', :'day', 500, 2000)
returning id as x2 \gset
select is(pg_temp.vd(:'v2', :'day'), '1/1/15000/12000/12000/0', 'a live trip is not');
update trips.trips set distance_m = 900, taken_cents = 2500 where id = :'x2';
select is(pg_temp.vd(:'v2', :'day'), '1/1/15000/12000/12000/0', 'nor are its updates while it is live');
update trips.trips set status = 'done', close_reason = 'arrived', ended_at = :'t1'::timestamptz + interval '90 minutes'
where id = :'x2';
select is(pg_temp.vd(:'v2', :'day'), '2/2/15000/12900/12900/2500',
          'a trip that closes is added with the distance and money it gathered while live');
update trips.trips set taken_cents = coalesce(taken_cents, 0) + 1000 where id = :'x1';
select is(pg_temp.vd(:'v2', :'day'), '2/2/15000/12900/12900/3500', 'money added to a closed trip is added to its day');
update trips.trips set close_reason = 'turned_back' where id = :'x1';
select is(pg_temp.vd(:'v2', :'day'), '2/1/0/12900/900/3500',
          'a paid run that turns out turned_back takes its paid run and expected takings with it');
update trips.trips set operating_day = :'day'::date - 1 where id = :'x2';
select is(pg_temp.vd(:'v2', :'day') || ' ' || pg_temp.vd(:'v2', :'day'::date - 1), '1/0/0/12000/0/1000 1/1/0/900/900/2500',
          'a trip moved to another operating day leaves the old one and joins the new');
delete from trips.trips where id = :'x1';
select is(pg_temp.vd(:'v2', :'day'), '0/0/0/0/0/0', 'a deleted trip leaves its day, as zeros');
select ok(pg_temp.in_step(:'day') and pg_temp.in_step(:'day'::date - 1), 'and both days are in step with their trips');

select null from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '10 minutes', 10, 1,
                                    format('[{"started_at": "%s", "status": "live", "route_key": "githurai-live"}]',
                                           :'t1'::timestamptz)::jsonb);
select is(pg_temp.vd(:'v1', :'day'), 'none', 'the engine''s live trip writes no row');
select null from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '130 minutes', 20, 1,
                                    format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "arrived", "route_key": "githurai-kencom", "distance_m": 18400},
                                             {"started_at": "%s", "status": "live", "route_key": "kencom-live"}]',
                                           :'t1'::timestamptz, :'t1'::timestamptz + interval '50 minutes',
                                           :'t1'::timestamptz + interval '2 hours')::jsonb);
select is(pg_temp.vd(:'v1', :'day'), '1/1/0/18400/18400/0', 'the engine closing it adds it');
select is((select trips_written from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '130 minutes', 21, 1,
                   format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "arrived", "route_key": "githurai-kencom", "distance_m": 18400},
                            {"started_at": "%s", "status": "live", "route_key": "kencom-live"}]',
                          :'t1'::timestamptz, :'t1'::timestamptz + interval '50 minutes',
                          :'t1'::timestamptz + interval '2 hours')::jsonb)),
          2, 'the engine writes the closed trip again');
select is(pg_temp.vd(:'v1', :'day'), '1/1/0/18400/18400/0', 'and that changes nothing');
select trips.close_stale((select id from trips.trips where vehicle_id = :'v1' and status = 'live'),
                         :'t1'::timestamptz + interval '150 minutes', null);
select is(pg_temp.vd(:'v1', :'day'), '2/1/0/18400/18400/0', 'a stale close adds the trip, but not as a paid run');
select null from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '3 hours', 30, 1,
                                    format('[{"started_at": "%s", "status": "live", "route_key": "kencom-live"}]',
                                           :'t1'::timestamptz + interval '2 hours')::jsonb);
select is(pg_temp.vd(:'v1', :'day'), '1/1/0/18400/18400/0', 'the engine resuming a stale-closed trip takes it out again');
select null from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '4 hours', 40, 1,
                                    format('[{"started_at": "%s", "ended_at": "%s", "status": "short", "reason": "short_turn", "route_key": "kencom-town", "distance_m": 6000}]',
                                           :'t1'::timestamptz + interval '2 hours', :'t1'::timestamptz + interval '3 hours')::jsonb);
select is(pg_temp.vd(:'v1', :'day'), '2/2/0/24400/24400/0', 'and adds it back when it closes it as a short turn');

select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 003A', null)).id as v3 \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, route_key, operating_day, distance_m)
values (:'a', :'v3', 'live', :'t1'::timestamptz - interval '1 day', 'silent-live', :'day'::date - 1, 700);
select is(trips.job_close_stale_trips(interval '1 hour') || ' ' || pg_temp.vd(:'v3', :'day'::date - 1), '1 1/0/0/700/0/0',
          'the stale-trip job closes a silent tracker''s live trip and adds it to its day');
select ok(exists(select 1 from pg_locks l
                 where l.locktype = 'advisory' and l.pid = pg_backend_pid() and l.granted and l.objsubid = 1
                   and ((l.classid::bigint << 32) | l.objid::bigint) = hashtextextended('payments.job_process_inbox', 0)),
          'and it holds the placing pass''s lock to commit, so the two never take vehicle-day rows in crossed order');

insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day,
                        taken_cents)
values (:'a', :'v2', 'done', :'t1'::timestamptz + interval '8 hours', :'t1'::timestamptz + interval '490 minutes',
        'ngong-town', 'arrived', :'day', 1000),
       (:'a', :'v2', 'done', :'t1'::timestamptz + interval '500 minutes', :'t1'::timestamptz + interval '530 minutes',
        'ngong-town', 'arrived', :'day', 3000);
select trips.job_refresh_expected_takings(28, 2);
select is(pg_temp.vd(:'v2', :'day'), '2/2/4000/0/0/4000',
          'the expected-takings refresh adds each paid run''s new median to its day');
select ok(exists(select 1 from pg_locks l
                 where l.locktype = 'advisory' and l.pid = pg_backend_pid() and l.granted and l.objsubid = 1
                   and ((l.classid::bigint << 32) | l.objid::bigint) = hashtextextended('payments.job_process_inbox', 0)),
          'and it holds the placing pass''s lock to commit, so the two never take vehicle-day rows in crossed order');

select payments.inbox_append('daraja_c2b', convert_to('{"TransID":"QVD1"}', 'UTF8')) as in1 \gset
select payments.inbox_mark_parsed(:'in1', 'QVD1', format('{"amount_cents": 4000, "trans_time": "%s", "shortcode": "881100"}',
                                                         :'t1'::timestamptz + interval '20 minutes')::jsonb);
select is((select matched from payments.job_process_inbox(100)), 1, 'the matcher matches a fare to the first trip');
select is(pg_temp.vd(:'v1', :'day'), '2/2/0/24400/24400/4000', 'and the fare is added to its day');
select is((payments.mark_reversed(:'finance', (select id from payments.payments where trans_id = 'QVD1'),
                                  'Safaricom reversal R1')).state || ' ' || pg_temp.vd(:'v1', :'day'),
          'reversed 2/2/0/24400/24400/0', 'a reversal takes it off again');
insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id, state, reason)
values (:'a', 'QVD2', 'daraja_c2b', 3000, :'t1'::timestamptz + interval '135 minutes', :'day', :'v1', 'unmatched',
        'no trip found')
returning id as u1 \gset
select is((payments.assign_unmatched(:'owner_a', :'a', :'u1',
                                     (select id from trips.trips where vehicle_id = :'v1' and close_reason = 'short_turn'),
                                     'conductor confirmed')).state || ' ' || pg_temp.vd(:'v1', :'day'),
          'assigned 2/2/0/24400/24400/3000', 'a fare assigned by hand is added to the day of the trip it was assigned to');
select ok(pg_temp.in_step(:'day') and pg_temp.in_step(:'day'::date - 1),
          'and after every writer, both days are still in step with their trips');

select ok(not has_table_privilege('rada_api', 'trips.vehicle_days', 'select')
          and not has_table_privilege('rada_worker', 'trips.vehicle_days', 'select'),
          'no role reads the rollup except through procedures');
set local role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'b', true);
select is((select count(*) from trips.vehicle_days), 0::bigint, 'another tenant sees no vehicle days');
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from trips.vehicle_days), 4::bigint, 'and the owning tenant sees its own');
reset role;
select set_config('app.tenant_id', '', true);

update trips.trips set tenant_id = :'b'
where vehicle_id = :'v2' and started_at = :'t1'::timestamptz + interval '8 hours';
select is(pg_temp.vd(:'v2', :'day', :'a') || ' ' || pg_temp.vd(:'v2', :'day', :'b'), '1/1/2000/0/0/3000 1/1/2000/0/0/1000',
          'a trip moved to another tenant leaves the first tenant''s row for its own, so no row sums two tenants');
select ok(pg_temp.in_step(:'day'), 'and the day is still in step');

update trips.vehicle_days set taken_cents = taken_cents + 1
where tenant_id = :'a' and vehicle_id = :'v2' and operating_day = :'day';
select is((select i.detail ->> 'vehicle_days_out_of_step' from payments.job_invariants(:'day') i
           where i.name = 'vehicle_day_totals'), '1', 'a rollup row out of step with its trips is reported');
update trips.vehicle_days set taken_cents = taken_cents - 1
where tenant_id = :'a' and vehicle_id = :'v2' and operating_day = :'day';
update trips.vehicle_days set paid_distance_m = paid_distance_m - 1
where tenant_id = :'a' and vehicle_id = :'v1' and operating_day = :'day';
select is((select i.detail ->> 'vehicle_days_out_of_step' from payments.job_invariants(:'day') i
           where i.name = 'vehicle_day_totals'), '1', 'and so is one whose paid runs'' distance is out of step');
update trips.vehicle_days set paid_distance_m = paid_distance_m + 1
where tenant_id = :'a' and vehicle_id = :'v1' and operating_day = :'day';
select throws_ok(format('update trips.vehicle_days set paid_distance_m = distance_m + 1 where vehicle_id = %L and operating_day = %L',
                        :'v1', :'day'),
                 '23514', null, 'the paid runs'' distance can never be more than the day''s whole distance');
insert into trips.vehicle_days(tenant_id, operating_day, vehicle_id, trips, paid_runs, expected_cents, distance_m,
                               paid_distance_m, taken_cents)
values (:'a', :'day'::date - 2, :'v1', 1, 0, 0, 0, 0, 0);
select is(pg_temp.in_step(:'day'::date - 2), false, 'and so is a row for a day without the trips it counts');
delete from trips.vehicle_days where vehicle_id = :'v1' and operating_day = :'day';
select is(pg_temp.in_step(:'day'), false, 'and a day whose closed trips have no row');

select * from finish();
