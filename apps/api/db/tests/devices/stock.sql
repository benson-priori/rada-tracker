-- Inventory: Luhn, add_to_stock, commissioning, listing and filters, profiles, SIM attestation, quarantine, RLS.
select plan(65);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239563100') as good \gset

select is(devices.luhn_ok('354002395635202'), true, 'known good IMEI passes Luhn');
select is(devices.luhn_ok('354002395635203'), false, 'wrong check digit fails Luhn');
select is(devices.luhn_ok('35400239563520'), false, 'fourteen digits fail');

select devices.note_rejected(:'good', '10.0.0.1:1');
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, null)', :'support', :'good', 'FMB140'), 'RD403', 'permission_denied', 'support cannot add stock');
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, null)', :'owner_a', :'good', 'FMB140'), 'RD403', 'not_staff', 'tenant users cannot add stock');
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, null)', :'super', '12345', 'FMB140'), 'RD400', 'imei_invalid', 'short IMEI refused');
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, null)', :'super', '354002395635203', 'FMB140'), 'RD400', 'imei_check_digit', 'wrong check digit refused');
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, %L)', :'super', :'good', 'FMB140', '12'), 'RD400', 'iccid_invalid', 'short ICCID refused');
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, null)', :'super', :'good', 'FMB999'), 'RD400', 'model_unknown', 'unknown model refused');
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, null, %L)', :'super', :'good', 'FMB140', 'K!'), 'RD400', 'plate_invalid', 'bad plate refused');

select is((select (status, plate, sim_iccid) from devices.add_to_stock(:'super', :'good', 'FMB140', '89254000000000000001', '  kda   482q ')), ('stock'::text, 'KDA 482Q'::text, '89254000000000000001'::text), 'new device enters stock with normalised plate');
select is((select count(*) from devices.rejected_connections where imei = :'good'), 0::bigint, 'adding to stock clears the rejection row');
select is((select count(*) from audit.log where what = 'devices.stock_added' and meta->>'imei' = :'good'), 1::bigint, 'stock add is audited');
select is((select (plate, sim_iccid) from devices.add_to_stock(:'super', :'good', 'FMB150', null)), ('KDA 482Q'::text, '89254000000000000001'::text), 're-adding keeps plate and SIM when not given');
select is((select model from devices.devices where imei = :'good'), 'FMB150', 'and updates the model');
select tap.luhn_imei('35400239563200') as other \gset
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, %L)', :'super', :'other', 'FMB140', '89254000000000000001'), 'RD409', 'iccid_in_use', 'a SIM cannot be on two devices');
update devices.devices set status = 'assigned', tenant_id = :'a' where imei = :'good';
select tap.throws_hint(format('select devices.add_to_stock(%L, %L, %L, null)', :'super', :'good', 'FMB140'), 'RD409', 'device_not_in_stock', 'an assigned device cannot be re-added');

select devices.mark_commissioned(:'super', :'good');
select is((select commissioned_at is not null from devices.devices where imei = :'good'), true, 'commissioning is recorded');
select tap.throws_hint(format('select devices.mark_commissioned(%L, %L)', :'super', :'other'), 'RD404', 'device_unknown', 'unknown device cannot be commissioned');

select tap.mk_device(:'other', :'b', 'offline', 'KDB 100B');
select tap.luhn_imei('35400239563300') as stocked \gset
select tap.mk_device(:'stocked', null, 'stock', 'KDC 200C');
update devices.devices set online = true, last_seen = now() where imei = :'other';
select is((select count(*) from devices.list_devices(:'super', '{}')), 3::bigint, 'staff list every device');
select is((select count(*) from devices.list_devices(:'super', '{"status": "stock"}')), 1::bigint, 'filter by status');
select is((select count(*) from devices.list_devices(:'super', format('{"tenant_id": "%s"}', :'b')::jsonb)), 1::bigint, 'filter by tenant');
select is((select count(*) from devices.list_devices(:'super', '{"online": true}')), 1::bigint, 'filter by online');
select is((select count(*) from devices.list_devices(:'super', format('{"imei": "%s"}', left(:'good', 13))::jsonb)), 1::bigint, 'filter by IMEI prefix');
select is((select count(*) from devices.list_devices(:'super', '{"plate": "kd"}')), 3::bigint, 'plate prefix is case-insensitive');
select is((select count(*) from devices.list_devices(:'super', '{"limit": 2}')), 2::bigint, 'limit applies');
select is((select imei from devices.list_devices(:'super', '{"limit": 1}')), :'good', 'in IMEI order, whoever was heard last');
create function pg_temp.walk(p_actor uuid, p_filter jsonb) returns text language sql as $$
    select coalesce(string_agg(t.imei, ',' order by t.ordinality), '')
    from devices.list_devices(p_actor, p_filter) with ordinality t
$$;
select is(pg_temp.walk(:'super', '{"after_imei": ""}'), format('%s,%s,%s', :'good', :'other', :'stocked'),
          'after_imei pages in IMEI order, from the first with an empty cursor');
select is(pg_temp.walk(:'super', format('{"after_imei": "%s"}', :'good')::jsonb), format('%s,%s', :'other', :'stocked'),
          'and from just past the cursor');
select is(pg_temp.walk(:'super', format('{"after_imei": "%s", "limit": 1}', :'good')::jsonb), :'other',
          'a page keeps the limit');
select is(pg_temp.walk(:'super', format('{"after_imei": "%s"}', :'stocked')::jsonb), '', 'past the last IMEI the walk ends');
select is(pg_temp.walk(:'super', '{"after_imei": "", "status": "stock"}'), :'stocked', 'and keeps the other filters');
select is(pg_temp.walk(:'super', format('{"q": "%s"}', right(:'other', 4))::jsonb), :'other', 'q finds any part of the IMEI');
select is(pg_temp.walk(:'super', '{"q": " kdb100 "}'), :'other', 'and any part of the plate, any case, spaces ignored');
select is(pg_temp.walk(:'super', '{"q": "%"}'), '', 'a % in q matches only itself');
select is(pg_temp.walk(:'super', '{"q": "   "}'), format('%s,%s,%s', :'good', :'other', :'stocked'), 'and a search of spaces is no search');
select is(pg_temp.walk(:'super', '{"limit": 1, "offset": 1}'), :'other', 'offset reaches a later page');
select is(pg_temp.walk(:'super', '{"offset": 3}'), '', 'and past the last tracker the page is empty');
select is(devices.devices_count(:'super', '{"limit": 1, "offset": 2}'), 3::bigint, 'the count ignores the page');
select is(devices.devices_count(:'super', '{"q": "kdb"}'), 1::bigint, 'and takes the filter the list takes');
select tap.throws_hint(format('select devices.devices_count(%L, %L)', :'owner_a', '{}'), 'RD403', 'not_staff', 'a count refuses who the list refuses');
select tap.throws_hint(format('select devices.devices_count(%L, %L)', :'super', '{"colour": "red"}'), 'RD400', 'filter_invalid', 'and what the list refuses');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'super', '{"q": "12345678901234567"}'), 'RD400', 'filter_invalid', 'a search over 16 characters is refused');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'super', '{"offset": -1}'), 'RD400', 'filter_invalid', 'a negative offset is refused');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'super', '{"limit": 2.5}'), 'RD400', 'filter_invalid', 'a fractional limit is refused, not a failed cast');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'super', '{"after_imei": "35a"}'), 'RD400', 'filter_invalid', 'a cursor that is not digits is refused');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'super', '{"after_imei": 354}'), 'RD400', 'filter_invalid', 'as is one that is not a string');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'super', '{"colour": "red"}'), 'RD400', 'filter_invalid', 'unknown filter key refused');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'super', '{"tenant_id": "nope"}'), 'RD400', 'filter_invalid', 'bad uuid refused');
select tap.throws_hint(format('select * from devices.list_devices(%L, %L)', :'owner_a', '{}'), 'RD403', 'not_staff', 'wrong actor kind refused');
select devices.note_rejected('111111111111111', '10.0.0.2:1');
select is((select imei from devices.list_rejected(:'support')), '111111111111111', 'support can list rejected connections');

select is((select params->>'1000' from devices.get_profile('FMB140')), '300', 'seeded profile is readable');
select tap.throws_hint('select devices.get_profile(''FMB999'')', 'RD404', 'profile_not_found', 'unknown profile is 404');
select tap.throws_hint(format('select devices.set_profile(%L, %L, %L, %L)', :'super', 'FMB140', 'v5', '{"2004": 1}'), 'RD400', 'profile_invalid', 'non-string param value refused');
select devices.set_profile(:'super', 'FMB140', 'psv-standard-v5', '{"1000": "300", "2004": "example.invalid"}');
select is((select (name, params->>'2004') from devices.get_profile('FMB140')), ('psv-standard-v5'::text, 'example.invalid'::text), 'profile upsert works');

set role rada_listener;
select is(devices.attest_sim(:'stocked', '89254000000000000002'), true, 'first attestation binds the SIM');
select is(devices.attest_sim(:'stocked', '89254000000000000002'), true, 'matching attestation passes');
select is(devices.attest_sim(:'stocked', '89254000000000000003'), false, 'mismatch fails');
select tap.throws_hint(format('select devices.attest_sim(%L, %L)', :'stocked', 'abc'), 'RD400', 'iccid_invalid', 'garbage ICCID refused');
reset role;
select is((select (quarantined, attested_iccid, sim_iccid) from devices.devices where imei = :'stocked'), (false, '89254000000000000003'::text, '89254000000000000002'::text), 'a mismatch is flagged, not quarantined, and records the reported ICCID');
select is((select count(*) from core.events where type = 'device.attestation_failed' and aggregate = 'device:' || :'stocked'), 1::bigint, 'attestation failure emits an event');
select devices.clear_quarantine(:'super', :'stocked', true, '89254000000000000003');
select is((select (quarantined, sim_iccid) from devices.devices where imei = :'stocked'), (false, '89254000000000000003'::text), 'staff clear quarantine and accept the new SIM');

set role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'a', true);
select is((select string_agg(imei, ',') from devices.devices), :'good', 'RLS as rada_owner shows only tenant A devices');
select set_config('app.tenant_id', '', true);
select is((select count(*) from devices.devices), 0::bigint, 'no tenant context shows nothing');
reset role;
set role rada_api;
select throws_ok('select * from devices.devices', '42501', null, 'rada_api cannot read the table');
reset role;

select * from finish();
