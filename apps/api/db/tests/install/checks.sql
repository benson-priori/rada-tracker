-- Check windows on the database's clock (A9) and a pass held to telemetry (A2): job_check_begin, the two reads a
-- technician polls, install.check_evidence with each of its reasons, the gate in job_record_check and the re-check
-- in job_activate. now() is fixed inside the test transaction, so time passing is a fixture that moves
-- received_at or a stored start back.
select plan(76);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('technician') as tech \gset
select tap.mk_user('technician') as tech_other \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
insert into identity.devices(id, user_id, secret_hash, name, platform)
values (gen_random_uuid(), :'tech', repeat('c', 64), 'tech phone', 'android'),
       (gen_random_uuid(), :'tech_other', repeat('d', 64), 'other phone', 'android');
select install.technician_upsert(:'ops', :'tech', 'Rada Nairobi', null, true);
select install.technician_upsert(:'ops', :'tech_other', 'Rada Nairobi', null, true);
select tap.luhn_imei('35400239611100') as d1 \gset
select tap.luhn_imei('35400239611200') as d2 \gset
select tap.luhn_imei('35400239611300') as d3 \gset
select tap.luhn_imei('35400239611400') as d4 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 101A');
select tap.mk_device(:'d2', :'a', 'assigned', 'KDA 102A');
select tap.mk_device(:'d3', :'a', 'assigned', 'KDA 104A');
select tap.mk_device(:'d4', :'a', 'assigned', 'KDA 105A');

select (install.job_create(:'ops', (install.request_create(:'owner_a', :'a', 'KDA 101A', '+254711000001', null)).id,
                           :'tech', now() + interval '1 day')).id as job1 \gset
select (install.job_create(:'ops', (install.request_create(:'owner_a', :'a', 'KDA 102A', '+254711000002', null)).id,
                           :'tech', now() + interval '1 day')).id as job2 \gset
select (install.job_create(:'ops', (install.request_create(:'owner_a', :'a', 'KDA 103A', '+254711000003', null)).id,
                           :'tech', now() + interval '1 day')).id as job3 \gset
select (install.job_create(:'ops', (install.request_create(:'owner_a', :'a', 'KDA 104A', '+254711000004', null)).id,
                           :'tech', now() + interval '1 day')).id as job4 \gset
select install.job_scan(:'tech', :'job1', :'d1');
select install.job_scan(:'tech', :'job2', :'d2');
select install.job_scan(:'tech', :'job4', :'d3');

-- The window.
select is(install.job_check_begin(:'tech', :'job2', 'power', false), now(), 'a window starts on the database clock');
update install.job_check_starts set started_at = now() - interval '5 minutes' where job_id = :'job2' and kind = 'power';
select is(install.job_check_begin(:'tech', :'job2', 'power', false), now() - interval '5 minutes',
          'a repeat returns the stored start, because the phone retries');
select is(install.job_check_begin(:'tech', :'job2', 'power', true), now(), 'a restart moves the start to now');
select is((select count(*) from install.job_check_starts where job_id = :'job2' and kind = 'power'), 1::bigint,
          'one window per kind');
select tap.throws_hint(format('select install.job_check_begin(%L, %L, %L, false)', :'tech', :'job2', 'tamper'),
                       'RD400', 'check_kind_invalid', 'only power, ignition, gps and sim have a window');
select tap.throws_hint(format('select install.job_check_begin(%L, %L, %L, null)', :'tech', :'job2', 'gps'),
                       'RD400', 'restart_invalid', 'whether the window restarts is always stated');
select tap.throws_hint(format('select install.job_check_begin(%L, %L, %L, false)', :'tech', :'job3', 'gps'),
                       'RD409', 'job_state', 'a job that has not scanned a unit has no window');
select tap.throws_hint(format('select install.job_check_begin(%L, %L, %L, false)', :'tech_other', :'job2', 'gps'),
                       'RD404', 'job_not_found', 'another technician cannot begin a window on the job');
select install.job_check_begin(:'tech', :'job2', k, false) from unnest(array['ignition', 'gps', 'sim']) k;

-- Evidence: nothing yet, then a backlog, then fresh reports.
select is(install.check_evidence(:'job2', 'power'), 'no_report', 'no report since the start proves no power');
select is(install.check_evidence(:'job2', 'gps'), 'no_fix', 'nor a fix');
select is(install.check_evidence(:'job2', 'ignition'), 'no_on_off', 'nor an ignition cycle');
select is(install.check_evidence(:'job2', 'sim'), 'not_attested', 'nor the SIM');
select tap.throws_hint(format('select install.job_record_check(%L, %L, %L, %L, %L)', :'tech', :'job2', 'power', 'pass', '{}'),
                       'RD409', 'check_unproven', 'a pass that telemetry does not prove is refused');
select * from telemetry.ingest_batch(:'d2', 'tap:2', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '10 minutes', -1.30, 36.80, '{"239": 0}'),
                      tap.rec(now() - interval '9 minutes', -1.30, 36.80, '{"239": 1}'),
                      tap.rec(now() - interval '8 minutes', -1.30, 36.80, '{"239": 0}')));
select is(install.check_evidence(:'job2', 'power'), 'no_report',
          'a backlog flushed after the start, recorded before it, proves no power');
select is(install.check_evidence(:'job2', 'gps'), 'no_fix', 'nor a fix');
select is(install.check_evidence(:'job2', 'ignition'), 'no_on_off', 'nor an ignition cycle');
select * from telemetry.ingest_batch(:'d2', 'tap:2', decode('0803', 'hex'),
    jsonb_build_array(jsonb_set(tap.rec(now() - interval '30 seconds', -1.30, 36.80), '{sats}', '2')));
select is(install.check_evidence(:'job2', 'power'), 'proven', 'a fresh report proves power');
select is(install.check_evidence(:'job2', 'gps'), 'no_fix', 'but a fix from two satellites proves no position');
select * from telemetry.ingest_batch(:'d2', 'tap:2', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '20 seconds', -1.30, 36.80, '{"66": 28000}')));
select is(install.check_evidence(:'job2', 'gps'), 'proven', 'a fresh fix from enough satellites proves the position');
select is((select received_at from telemetry.positions where imei = :'d2' and time = now() - interval '10 minutes'),
          now(), 'the backlog did arrive after the start');

-- Ignition: a vehicle already running, then a full cycle.
select * from telemetry.ingest_batch(:'d2', 'tap:2', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '70 seconds', -1.30, 36.80, '{"239": 1}')));
update telemetry.positions set received_at = now() - interval '60 seconds'
where imei = :'d2' and time = now() - interval '70 seconds';
select * from telemetry.ingest_batch(:'d2', 'tap:2', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '50 seconds', -1.30, 36.80, '{"239": 1}'),
                      tap.rec(now() - interval '40 seconds', -1.30, 36.80, '{"239": 0}')));
select is(install.check_evidence(:'job2', 'ignition'), 'no_on_off',
          'a vehicle running before the start must be switched off and on again');
select * from telemetry.ingest_batch(:'d2', 'tap:2', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '15 seconds', -1.30, 36.80, '{"239": 1}'),
                      tap.rec(now() - interval '5 seconds', -1.30, 36.80, '{"239": 0, "66": 28000}', 7)));
select is(install.check_evidence(:'job2', 'ignition'), 'proven', 'off, then on, then off proves ignition');

-- The seed: only the last report in the 120 s before the start.
select install.job_check_begin(:'tech', :'job4', 'ignition', false);
select * from telemetry.ingest_batch(:'d3', 'tap:3', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '200 seconds', -1.30, 36.80, '{"239": 0}'),
                      tap.rec(now() - interval '50 seconds', -1.30, 36.80, '{"239": 1}'),
                      tap.rec(now() - interval '40 seconds', -1.30, 36.80, '{"239": 0}')));
update telemetry.positions set received_at = now() - interval '200 seconds'
where imei = :'d3' and time = now() - interval '200 seconds';
select is(install.check_evidence(:'job4', 'ignition'), 'no_on_off', 'an off older than 120 s is not the first off');
select tap.throws_hint(format('select install.job_record_check(%L, %L, %L, %L, %L)', :'tech', :'job4', 'ignition', 'pass', '{}'),
                       'RD409', 'check_unproven', 'so an ignition pass is refused');
select * from telemetry.ingest_batch(:'d3', 'tap:3', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '100 seconds', -1.30, 36.80, '{"239": 0}')));
update telemetry.positions set received_at = now() - interval '90 seconds'
where imei = :'d3' and time = now() - interval '100 seconds';
select is(install.check_evidence(:'job4', 'ignition'), 'proven', 'a recent off before the start is the first off');
select is((install.job_record_check(:'tech', :'job4', 'ignition', 'pass', '{}')).result, 'pass',
          'and the pass is stored');
select tap.throws_hint(format('select install.job_record_check(%L, %L, %L, %L, %L)', :'tech', :'job4', 'power', 'pass', '{}'),
                       'RD409', 'check_not_begun', 'a pass with no window begun is refused');
select is((install.job_record_check(:'tech', :'job4', 'gps', 'fail', '{}')).result, 'fail',
          'a fail needs no window and no evidence');
select install.job_scan(:'tech', :'job4', :'d4');
select is((select count(*) from install.job_check_starts where job_id = :'job4'), 0::bigint,
          'a rescan of another unit drops every window');
select is(install.check_evidence(:'job4', 'ignition'), 'not_begun', 'so the old evidence is not_begun on the new unit');

-- Evidence that does not count, and a SIM that is not the stocked one.
select install.job_check_begin(:'tech', :'job4', k, false) from unnest(array['power', 'gps', 'sim']) k;
select * from telemetry.ingest_batch(:'d4', 'tap:4', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '10 seconds', 0, 0)));
select is(install.check_evidence(:'job4', 'gps'), 'no_fix', 'a fix at 0,0 proves no position, whatever its satellites');
select is(install.check_evidence(:'job4', 'power'), 'proven', 'though the report proves power');
update telemetry.positions set quarantined = true where imei = :'d4';
select is(install.check_evidence(:'job4', 'power'), 'no_report', 'unless the report is quarantined');
update telemetry.positions set quarantined = false where imei = :'d4';
update install.job_check_starts set started_at = now() - interval '16 minutes' where job_id = :'job4' and kind = 'power';
select is(install.check_evidence(:'job4', 'power'), 'no_report',
          'or it arrived more than 15 minutes after the start');
select devices.attest_sim(:'d4', '8925402100000000044');
select devices.attest_sim(:'d4', '8925402100000000099');
update devices.devices set quarantined = false where imei = :'d4';
select is(install.check_evidence(:'job4', 'sim'), 'sim_mismatch',
          'a SIM attested since the start that is not the stocked card proves nothing, quarantine cleared or not');
select tap.throws_hint(format('select install.job_record_check(%L, %L, null, %L, %L)', :'tech', :'job4', 'fail', '{}'),
                       'RD400', 'check_kind_invalid', 'a check always names its kind');
select tap.throws_hint(format('select install.job_record_check(%L, %L, %L, null, %L)', :'tech', :'job4', 'gps', '{}'),
                       'RD400', 'check_result_invalid', 'and its result');

-- SIM.
select devices.attest_sim(:'d2', '8925402100000000022');
select is(install.check_evidence(:'job2', 'sim'), 'proven', 'a SIM attested since the start proves the card');
select is((install.job_record_check(:'tech', :'job2', 'power', 'pass', '{}')).result, 'pass', 'a proven pass is stored');
select install.job_check_begin(:'tech', :'job2', 'power', true);
select is((select count(*) from install.job_checks where job_id = :'job2' and kind = 'power'), 0::bigint,
          'a restart drops the check measured in the old window');

-- The reads.
select is((select imei from install.job_device_status(:'tech', :'job2')), :'d2', 'the technician reads the scanned unit');
select ok((select power_started_at = now() and gps_started_at = now() and at = now()
           from install.job_device_status(:'tech', :'job2')), 'with each window start and the database clock');
select is((select voltage_mv from install.job_device_status(:'tech', :'job2')), 28000,
          'and the external supply of the latest report');
select is((select speed from install.job_device_status(:'tech', :'job2')), 7, 'and its speed');
select is((select speed from install.job_positions(:'tech', :'job2', null) order by time desc limit 1), 7,
          'each position carries its speed');
select is((select imei from install.job_device_status(:'ops', :'job2')), :'d2',
          'staff with technicians_view read the unit too');
select ok((select count(*) from install.job_positions(:'ops', :'job2', null)) > 0, 'and its positions');
select tap.throws_hint(format('select * from install.job_device_status(%L, %L)', :'tech_other', :'job2'),
                       'RD404', 'job_not_found', 'another technician reads nothing');
select tap.throws_hint(format('select * from install.job_device_status(%L, %L)', :'finance', :'job2'),
                       'RD404', 'job_not_found', 'nor does staff without technicians_view');
select tap.throws_hint(format('select * from install.job_positions(%L, %L, null)', :'tech', :'job3'),
                       'RD409', 'job_state', 'a job not running checks has no positions to read');
update install.jobs set status = 'checks_running' where id = :'job3';
select tap.throws_hint(format('select * from install.job_device_status(%L, %L)', :'tech', :'job3'),
                       'RD409', 'job_no_device', 'a running job with no unit has no status');
select tap.throws_hint(format('select * from install.job_positions(%L, %L, null)', :'tech', :'job3'),
                       'RD409', 'job_no_device', 'nor positions');
update install.jobs set status = 'scheduled' where id = :'job3';
select is((select count(*) from install.job_positions(:'tech', :'job2', null)), 10::bigint,
          'positions reach back 15 minutes of device time, backlog included');
update telemetry.positions set quarantined = true where imei = :'d2' and time = now() - interval '5 seconds';
select is((select count(*) from install.job_positions(:'tech', :'job2', null)), 9::bigint, 'quarantined rows are left out');
update telemetry.latest set quarantined = true where imei = :'d2';
select ok((select time is null and lat is null and voltage_mv is null and speed is null and imei = :'d2'
           from install.job_device_status(:'tech', :'job2')), 'and a quarantined latest position is not shown');
update telemetry.latest set quarantined = false where imei = :'d2';
update telemetry.latest set time = now() - interval '20 minutes' where imei = :'d2';
select ok((select time = now() - interval '20 minutes' and received_at = now() and lat is null and lon is null
                  and sats is null and ignition is null and voltage_mv is null and speed is null
           from install.job_device_status(:'tech', :'job2')),
          'a latest recorded before the reach shows its times, never where the unit was');
update telemetry.latest set received_at = now() - interval '20 minutes' where imei = :'d2';
select ok((select time is null and received_at is null and imei = :'d2' from install.job_device_status(:'tech', :'job2')),
          'and nothing of a latest that arrived before the reach');
update telemetry.latest set time = now() - interval '5 seconds', received_at = now() where imei = :'d2';
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 100A', 'Toyota Hiace')).id as v0 \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to)
values (:'a', :'v0', :'d2', now() - interval '1 hour', now() - interval '25 seconds');
select is((select count(*) from install.job_positions(:'tech', :'job2', null)), 2::bigint,
          'a unit that left a vehicle shows only the positions recorded after it left');
select ok((select lat is not null from install.job_device_status(:'tech', :'job2')),
          'and a latest recorded after it left');
update fleet.vehicle_devices set effective_to = now() - interval '3 seconds'
where imei = :'d2' and vehicle_id = :'v0';
select ok((select time = now() - interval '5 seconds' and lat is null and voltage_mv is null and speed is null
           from install.job_device_status(:'tech', :'job2')),
          'but never where it was before it left');
delete from fleet.vehicle_devices where imei = :'d2' and vehicle_id = :'v0';
select * from telemetry.ingest_batch(:'d1', 'tap:1', decode('0803', 'hex'),
    (select jsonb_agg(tap.rec(now() - interval '800 seconds' + i * interval '1 second', -1.30, 36.80, '{"239": 0}'))
     from generate_series(1, 505) i));
select is((select count(*) from install.job_positions(:'tech', :'job1', null)), 500::bigint, 'a page is 500 rows');
select is((select count(*) from install.job_positions(:'tech', :'job1',
                                                      (select max(time) from install.job_positions(:'tech', :'job1', null)))),
          5::bigint, 'and the next page starts after the last time');
set local enable_seqscan = off;
select tap.explain_text(format('select p.time from telemetry.positions p where p.imei = %L and p.time > %L and not p.quarantined order by p.time limit 500', :'d1', now() - interval '15 minutes')) as plan_text \gset
set local enable_seqscan = on;
select ok(:'plan_text' like '%Index%' and :'plan_text' not like '%Seq Scan%',
          'the positions read has an (imei, time) index to use at volume: ' || replace(:'plan_text', chr(10), ' | '));

-- Activation holds every pass to the evidence again.
select install.job_check_begin(:'tech', :'job1', k, false) from unnest(array['power', 'ignition', 'gps', 'sim']) k;
select * from telemetry.ingest_batch(:'d1', 'tap:1', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '90 seconds', -1.30, 36.80, '{"239": 0}'),
                      tap.rec(now() - interval '60 seconds', -1.30, 36.80, '{"239": 1}'),
                      tap.rec(now() - interval '30 seconds', -1.30, 36.80, '{"239": 0}')));
select devices.attest_sim(:'d1', '8925402100000000011');
select install.job_record_check(:'tech', :'job1', k, 'pass', '{}') from unnest(array['power', 'ignition', 'gps', 'sim']) k;
select install.job_photo_record(:'tech', :'job1', 'before', 'jobs/c1/before.jpg', repeat('3', 64), 120000, 'image/jpeg');
select install.job_photo_record(:'tech', :'job1', 'after', 'jobs/c1/after.jpg', repeat('4', 64), 130000, 'image/jpeg');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 101A', 'Toyota Hiace')).id as v1 \gset
select tap.throws_hint(format('select fleet.vehicle_link_device(%L, %L, %L, %L, null)', :'owner_a', :'a', :'v1', :'d1'),
                       'RD409', 'device_on_other_job', 'an owner cannot fit a unit while its install job runs checks');
update devices.devices set quarantined = true where imei = :'d1';
select tap.throws_hint(format('select * from install.job_activate(%L, %L)', :'tech', :'job1'),
                       'RD409', 'checks_unproven', 'a unit quarantined since its pass does not go live');
update devices.devices set quarantined = false where imei = :'d1';
select is((install.job_activate(:'tech', :'job1')).status, 'live', 'with the evidence standing, the job goes live');
select tap.throws_hint(format('select * from install.job_device_status(%L, %L)', :'tech', :'job1'),
                       'RD409', 'job_state', 'and the technician can no longer read the unit');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 102A', 'Toyota Hiace')).id as v2 \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from) values (:'a', :'v2', :'d2', now());
select tap.throws_hint(format('select * from install.job_device_status(%L, %L)', :'tech', :'job2'),
                       'RD409', 'device_installed', 'a unit fitted by any path is no longer the technician''s to read');
select tap.throws_hint(format('select * from install.job_positions(%L, %L, null)', :'tech', :'job2'),
                       'RD409', 'device_installed', 'nor its positions');
select tap.throws_hint(format('select install.job_check_begin(%L, %L, %L, false)', :'tech', :'job2', 'gps'),
                       'RD409', 'device_installed', 'nor are its windows begun');
select tap.throws_hint(format('select install.job_identify(%L, %L)', :'tech', :'job2'),
                       'RD409', 'device_installed', 'nor can it be asked to identify');

-- Roles and row level security.
select ok(not has_function_privilege('rada_api', 'install.check_evidence(uuid,text)', 'execute'),
          'the evidence rule is internal');
select ok(not has_function_privilege('rada_worker', 'install.job_device_status(uuid,uuid)', 'execute'),
          'the worker cannot read a job''s unit');
set role rada_listener;
select throws_ok(format('select install.job_check_begin(%L, %L, %L, false)', :'tech', :'job2', 'gps'), '42501', null,
                 'the listener cannot begin a window');
reset role;
set role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'b', true);
select is((select count(*) from install.job_check_starts), 0::bigint, 'another tenant sees no windows');
select set_config('app.tenant_id', :'a', true);
select ok((select count(*) from install.job_check_starts) > 0, 'the job''s tenant sees its own');
reset role;

select * from finish();
