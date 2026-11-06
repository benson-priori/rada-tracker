-- The install workflow end to end: a request, a scheduled job, the scan with each of its refusals, the field
-- checks and photos, and job_activate as one transaction. Then the honest failure path, job_return.
select plan(62);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('technician') as tech \gset
select tap.mk_user('technician') as tech_nodev \gset
select tap.mk_user('technician') as tech_other \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
insert into identity.devices(id, user_id, secret_hash, name, platform)
values (gen_random_uuid(), :'tech', repeat('a', 64), 'tech phone', 'android'),
       (gen_random_uuid(), :'tech_other', repeat('b', 64), 'other phone', 'android');
select install.technician_upsert(:'ops', :'tech', 'Rada Nairobi', null, true);
select install.technician_upsert(:'ops', :'tech_nodev', 'Rada Nairobi', null, true);
select install.technician_upsert(:'ops', :'tech_other', 'Contractor', array[:'b'::uuid], true);
select tap.luhn_imei('35400239601100') as d1 \gset
select tap.luhn_imei('35400239601200') as d2 \gset
select tap.luhn_imei('35400239601300') as d3 \gset
select tap.luhn_imei('35400239601400') as d4 \gset
select tap.mk_device(:'d1', null, null, 'KDA 001A');
select tap.mk_device(:'d2', null, null, 'KDA 002A');
select tap.mk_device(:'d3', :'b', 'assigned', 'KDB 001B');
select tap.mk_device(:'d4', :'a', 'assigned', 'KDA 004A');
update devices.devices set quarantined = true where imei = :'d4';
select tap.mk_device(tap.luhn_imei('35400239601500'), :'b', 'retired') as b_retired \gset
select tap.mk_device(tap.luhn_imei('35400239601600'), :'b', 'assigned') as b_quarantined \gset
update devices.devices set quarantined = true where imei = :'b_quarantined';
select tap.mk_device(tap.luhn_imei('35400239601700'), :'b', 'assigned', 'KDB 002B') as b_fitted \gset
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KDB 002B') returning id as vb \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from)
values (:'b', :'vb', :'b_fitted', now() - interval '1 day');
create function pg_temp.scan_refusal(p_actor uuid, p_job uuid, p_imei text) returns text language plpgsql as $$
declare v_code text; v_hint text; v_msg text;
begin
    perform install.job_scan(p_actor, p_job, p_imei);
    return 'accepted';
exception when others then
    get stacked diagnostics v_code = returned_sqlstate, v_hint = pg_exception_hint, v_msg = message_text;
    return v_code || '/' || coalesce(v_hint, '') || '/' || v_msg;
end $$;

select (install.request_create(:'owner_a', :'a', 'kda 001a', '+254711222333', 'gate code 4')).id as req \gset
select is((install.request_row(:'req')).status, 'new', 'a request starts as new');
select is((install.request_row(:'req')).plate, 'KDA 001A', 'the plate is normalised');
select tap.throws_hint(format('select * from install.request_create(%L, %L, %L, %L, null)', :'owner_a', :'a', 'KDA 001A', '+254711222333'),
                       'RD409', 'request_open', 'one open request per plate');

select tap.throws_hint(format('select * from install.job_create(%L, %L, %L, now() + interval ''1 day'')', :'ops', :'req', :'tech_nodev'),
                       'RD409', 'technician_unavailable', 'a technician with no registered device cannot be scheduled');
select tap.throws_hint(format('select * from install.job_create(%L, %L, %L, now() + interval ''1 day'')', :'ops', :'req', :'tech_other'),
                       'RD403', 'fleet_not_allowed', 'a contractor cleared for another fleet is refused');
select (install.job_create(:'ops', :'req', :'tech', now() + interval '1 day')).id as job \gset
select is((install.job_row(:'job')).status, 'scheduled', 'the job starts scheduled');
select is((install.request_row(:'req')).status, 'scheduled', 'and the request follows it');
select tap.throws_hint(format('select * from install.job_create(%L, %L, %L, now() + interval ''2 days'')', :'ops', :'req', :'tech'),
                       'RD409', 'job_open', 'one open job per request');

select is((select count(*) from install.jobs_list(:'tech')), 1::bigint, 'the technician sees their job');
select is((select count(*) from install.jobs_list(:'tech_other')), 0::bigint, 'another technician sees nothing');
select is((select count(*) from install.jobs_list(:'tech_other', jsonb_build_object('technician_id', :'tech'))), 0::bigint,
          'naming the first technician changes nothing for the list');
select is(install.jobs_count(:'tech_other', jsonb_build_object('technician_id', :'tech')), 0::bigint, 'nor for the count');
select is(install.jobs_count(:'tech'), 1::bigint, 'the count reaches the technician''s own job');
select is(install.jobs_count(:'ops', '{"limit": 1, "offset": 5}'), 1::bigint, 'staff count every job, and the page is ignored');
select is((select count(*) from install.jobs_list(:'ops', '{"offset": 1}')), 0::bigint, 'an offset reaches a later page');
select is(install.jobs_count(:'ops', jsonb_build_object('q', lower(replace((install.request_row(:'req')).plate, ' ', '')))), 1::bigint,
          'q finds the plate in any case, spaces ignored');
select is(install.jobs_count(:'ops', '{"q": "%"}'), 0::bigint, 'and a % in q matches only itself');
select tap.throws_hint(format('select install.jobs_count(%L, %L)', :'owner_a', '{}'), 'RD403', 'permission_denied', 'a count refuses an owner');
select tap.throws_hint(format('select install.jobs_count(%L, %L)', :'ops', '{"colour": "red"}'), 'RD400', 'filter_invalid', 'an unknown key is refused');
select tap.throws_hint(format('select install.jobs_count(%L, %L)', :'ops', '{"q": "12345678901234567"}'), 'RD400', 'filter_invalid', 'as is a search over 16 characters');
select tap.throws_hint(format('select * from install.jobs_list(%L, %L)', :'ops', '{"offset": -1}'), 'RD400', 'filter_invalid', 'and a negative offset');
select tap.throws_hint(format('select install.job_get(%L, %L)', :'tech_other', :'job'),
                       'RD404', 'job_not_found', 'and cannot read it by id');

select tap.throws_hint(format('select * from install.job_scan(%L, %L, %L)', :'tech', :'job', '12345'),
                       'RD400', 'imei_invalid', 'a short imei is refused');
select tap.throws_hint(format('select * from install.job_scan(%L, %L, %L)', :'tech', :'job', '354002396099999'),
                       'RD404', 'device_unknown', 'a tracker outside inventory is refused');
select tap.throws_hint(format('select * from install.job_scan(%L, %L, %L)', :'tech', :'job', :'d3'),
                       'RD404', 'device_unknown', 'a tracker of another fleet reads as unknown');
select pg_temp.scan_refusal(:'tech', :'job', '354002396099999') as unknown_refusal \gset
select is(pg_temp.scan_refusal(:'tech', :'job', :'d3'), :'unknown_refusal',
          'with the same code, hint and message as one outside inventory');
select is(pg_temp.scan_refusal(:'tech', :'job', :'b_retired'), :'unknown_refusal',
          'so another fleet''s retired unit does not read as retired');
select is(pg_temp.scan_refusal(:'tech', :'job', :'b_quarantined'), :'unknown_refusal',
          'nor its quarantined one as faulty');
select is(pg_temp.scan_refusal(:'tech', :'job', :'b_fitted'), :'unknown_refusal',
          'nor its fitted one as installed');
select tap.throws_hint(format('select * from install.job_scan(%L, %L, %L)', :'tech', :'job', :'d4'),
                       'RD409', 'device_faulty', 'a quarantined tracker is refused');
select is((install.job_scan(:'tech', :'job', :'d1')).status, 'checks_running', 'a good scan starts the checks');
select is((install.job_scan(:'tech', :'job', :'d1')).imei, :'d1', 'scanning the same tracker again is a no-op');

select install.job_check_begin(:'tech', :'job', k, false) from unnest(array['power', 'ignition', 'gps', 'sim']) k;
select * from telemetry.ingest_batch(:'d1', 'tap:1', decode('0803', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '90 seconds', -1.30, 36.80, '{"239": 0}'),
                      tap.rec(now() - interval '60 seconds', -1.30, 36.80, '{"239": 1}'),
                      tap.rec(now() - interval '30 seconds', -1.30, 36.80, '{"239": 0}')));
select devices.attest_sim(:'d1', '8925402100000000011');
select install.job_record_check(:'tech', :'job', 'power', 'pass', '{"volts": 12.4}');
select tap.throws_hint(format('select * from install.job_record_check(%L, %L, %L, %L, %L)', :'tech', :'job', 'vibes', 'pass', '{}'),
                       'RD400', 'check_kind_invalid', 'an unknown check kind is refused');
select is(install.job_identify(:'tech', :'job'), install.job_identify(:'tech', :'job'),
          'identify queues one command, not one per tap');
select install.job_identify(:'tech', :'job') as ident \gset
select is((select status from install.job_identify_get(:'tech', :'job', :'ident')), 'queued',
          'the technician reads their own identify');
insert into devices.commands(imei, command, source, actor) values (:'d1', 'getver', 'api', :'owner_a')
returning id as owner_cmd \gset
select tap.throws_hint(format('select * from install.job_identify_get(%L, %L, %L)', :'tech', :'job', :'owner_cmd'),
                       'RD404', 'command_not_found', 'but never an owner''s command on the same unit');
insert into devices.commands(imei, command, source, actor) values (:'d1', 'getinfo', 'install', :'tech_other')
returning id as other_cmd \gset
select tap.throws_hint(format('select * from install.job_identify_get(%L, %L, %L)', :'tech', :'job', :'other_cmd'),
                       'RD404', 'command_not_found', 'nor another technician''s identify');
select is(install.job_identify(:'tech', :'job'), :'ident'::bigint,
          'and an identify another technician left queued is never handed to this one');
select tap.throws_hint(format('select * from install.job_activate(%L, %L)', :'tech', :'job'),
                       'RD409', 'checks_incomplete', 'activation needs every safety check to pass');
select install.job_record_check(:'tech', :'job', 'ignition', 'pass', '{}');
select install.job_record_check(:'tech', :'job', 'gps', 'pass', '{"sats": 9}');
select install.job_record_check(:'tech', :'job', 'sim', 'fail', '{}');
select tap.throws_hint(format('select * from install.job_activate(%L, %L)', :'tech', :'job'),
                       'RD409', 'checks_incomplete', 'a failed check is not a pass');
select install.job_record_check(:'tech', :'job', 'sim', 'pass', '{"iccid_matches": true}');
select is((select count(*) from install.job_checks_list(:'tech', :'job')), 4::bigint, 'a re-measured check replaces the first');
select tap.throws_hint(format('select * from install.job_activate(%L, %L)', :'tech', :'job'),
                       'RD409', 'photos_missing', 'activation needs a before and an after photo');
select install.job_photo_record(:'tech', :'job', 'before', 'jobs/1/before.jpg', repeat('1', 64), 120000, 'image/jpeg');
select install.job_photo_record(:'tech', :'job', 'after', 'jobs/1/after.jpg', repeat('2', 64), 130000, 'image/jpeg');
select tap.throws_hint(format('select * from install.job_photo_record(%L, %L, %L, %L, %L, 100, %L)', :'tech', :'job', 'plate', 'k', 'nothex', 'image/jpeg'),
                       'RD400', 'photo_invalid', 'a photo digest must be hex sha256');
select tap.throws_hint(format('select * from install.job_photo_record(%L, %L, %L, %L, %L, 120000, %L)', :'tech', :'job', 'after', 'jobs/1/again.jpg', repeat('1', 64), 'image/jpeg'),
                       'RD409', 'photo_reused', 'the before photo cannot also be the after photo');
select tap.throws_hint(format('select * from install.job_photo_record(%L, %L, null, %L, %L, 100, %L)', :'tech', :'job', 'k', repeat('5', 64), 'image/jpeg'),
                       'RD400', 'photo_invalid', 'a photo with no kind is refused, not a server error');
select tap.throws_hint(format('select * from install.job_photo_record(%L, %L, %L, %L, %L, 100, null)', :'tech', :'job', 'plate', 'k', repeat('5', 64)),
                       'RD400', 'photo_invalid', 'and so is one with no content type');
select is((install.job_photo_record(:'tech', :'job', 'before', 'jobs/1/before.jpg', repeat('1', 64), 120000, 'image/jpeg')).kind,
          'before', 'while the same photo of the same kind again is a retry');

select tap.throws_hint(format('select * from install.job_activate(%L, %L)', :'tech', :'job'),
                       'RD404', 'vehicle_not_found', 'the vehicle must exist before the install goes live');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', 'Toyota Hiace')).id as v1 \gset
select devices.session_started(:'d1', '10.0.0.1:5000');
select is((install.job_activate(:'tech', :'job')).status, 'live', 'with the vehicle in place the job goes live');
select tap.throws_hint(format('select * from install.job_identify_get(%L, %L, %L)', :'tech', :'job', :'ident'),
                       'RD409', 'job_state', 'and its identify is no longer the technician''s to read');
select ok((select tenant_id = :'a' and status = 'online' from devices.devices where imei = :'d1'),
          'a connected stock unit becomes the fleet''s, online, at activation');
select is((select tenant_id from telemetry.latest where imei = :'d1'), :'a'::uuid,
          'and its latest report moves with it, so the owner sees the vehicle at once');
select is((fleet.vehicle_get(:'owner_a', :'a', :'v1')).current_imei, :'d1', 'and the tracker is linked to the vehicle');
select is((install.request_row(:'req')).status, 'done', 'and the request is done');
select ok((select commissioned_at from devices.devices where imei = :'d1') is not null, 'and the device is commissioned');
select is((select count(*) from core.events where type in ('install.job_activated', 'install.owner_notified')),
          2::bigint, 'billing and the owner notice are both announced');
select is((install.job_activate(:'tech', :'job')).status, 'live', 'activating twice returns the live job unchanged');
select is((select count(*) from audit.log where what = 'devices.device_allocated' and tenant = :'a'
           and meta ->> 'imei' = :'d1' and meta ->> 'job_id' = :'job'), 1::bigint,
          'the allocation is audited once, with the job');

select (install.request_create(:'owner_a', :'a', 'KDA 002A', '+254711222444', null)).id as req2 \gset
select (install.job_create(:'ops', :'req2', :'tech', now() + interval '1 day')).id as job2 \gset
select tap.throws_hint(format('select * from install.job_scan(%L, %L, %L)', :'tech', :'job2', :'d1'),
                       'RD409', 'device_installed', 'a tracker already fitted cannot be scanned onto another job');
select install.job_scan(:'tech', :'job2', :'d2');
select is((install.job_return(:'tech', :'job2', 'no 12 V feed behind the dash')).status, 'returned',
          'a visit that cannot be finished is returned with a reason');
select is((install.request_row(:'req2')).status, 'new', 'and the request reopens for another visit');
select ok((select tenant_id is null and status = 'stock' from devices.devices where imei = :'d2'),
          'and a stock unit it scanned stays in stock');

select * from finish();
