-- devices.clear_quarantine: the expected ICCID the clerk saw, the mismatch refusal, the audit row, permissions.
select plan(20);

select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.luhn_imei('35400239563101') as d1 \gset
select tap.luhn_imei('35400239563102') as d2 \gset
select tap.luhn_imei('35400239563103') as d3 \gset
select tap.luhn_imei('35400239563104') as d4 \gset
select devices.add_to_stock(:'super', :'d1', 'FMB140', '89254000000000000011');
select devices.add_to_stock(:'super', :'d2', 'FMB140', '89254000000000000021');
select devices.add_to_stock(:'super', :'d3', 'FMB140', '89254000000000000031');
select devices.add_to_stock(:'super', :'d4', 'FMB140', '89254000000000000041');
set role rada_listener;
select devices.attest_sim(:'d1', '89254000000000000012');
select devices.attest_sim(:'d2', '89254000000000000022');
select devices.attest_sim(:'d3', '89254000000000000032');
reset role;
update devices.devices set quarantined = true where imei in (:'d1', :'d2', :'d3');

select has_function('devices', 'clear_quarantine', array['uuid', 'text', 'boolean', 'text'], 'four-argument clear_quarantine exists');
select hasnt_function('devices', 'clear_quarantine', array['uuid', 'text', 'boolean'], 'the three-argument one is gone');

select tap.throws_hint(format('select devices.clear_quarantine(%L, %L, true, %L)', :'support', :'d1', '89254000000000000012'), 'RD403', 'permission_denied', 'support cannot clear quarantine');
select tap.throws_hint(format('select devices.clear_quarantine(%L, %L, true)', :'support', :'d2'), 'RD403', 'permission_denied', 'the permission is checked before the missing ICCID');
select tap.throws_hint(format('select devices.clear_quarantine(%L, %L, true, %L)', :'super', '354002395631999', '89254000000000000012'), 'RD404', 'device_unknown', 'unknown device refused before the ICCID check');

select tap.throws_hint(format('select devices.clear_quarantine(%L, %L, true, %L)', :'super', :'d1', '89254000000000000099'), 'RD409', 'attestation_changed', 'accept with an ICCID the tracker no longer reports is refused');
select is((select (quarantined, sim_iccid, attested_iccid) from devices.devices where imei = :'d1'), (true, '89254000000000000011'::text, '89254000000000000012'::text), 'a refused clear writes nothing');
select is((select count(*) from audit.log where what = 'devices.quarantine_cleared' and meta->>'imei' = :'d1'), 0::bigint, 'a refused clear is not audited as cleared');

select lives_ok(format('select devices.clear_quarantine(%L, %L, true, %L)', :'super', :'d1', '89254000000000000012'), 'accept with the ICCID the clerk saw clears');
select is((select (quarantined, sim_iccid) from devices.devices where imei = :'d1'), (false, '89254000000000000012'::text), 'the ICCID the clerk saw becomes the inventory ICCID');
select is((select meta from audit.log where what = 'devices.quarantine_cleared' and meta->>'imei' = :'d1'),
          jsonb_build_object('imei', :'d1', 'accepted_iccid', true, 'attested_iccid', '89254000000000000012',
                             'previous_iccid', '89254000000000000011', 'expected_iccid', '89254000000000000012'),
          'the audit row names the expected ICCID next to the attested and previous ones');

select tap.throws_hint(format('select devices.clear_quarantine(%L, %L, true)', :'super', :'d2'), 'RD400', 'expected_iccid_required', 'accept without the ICCID the clerk saw is refused');
select is((select (quarantined, sim_iccid) from devices.devices where imei = :'d2'), (true, '89254000000000000021'::text), 'a refused accept without the ICCID writes nothing');
select is((select count(*) from audit.log where what = 'devices.quarantine_cleared' and meta->>'imei' = :'d2'), 0::bigint, 'a refused accept without the ICCID is not audited');

select lives_ok(format('select devices.clear_quarantine(%L, %L, false, %L)', :'super', :'d3', '89254000000000000099'), 'without accept the expected ICCID is not checked');
select is((select (quarantined, sim_iccid) from devices.devices where imei = :'d3'), (false, '89254000000000000031'::text), 'without accept the inventory ICCID stays');
select is((select meta from audit.log where what = 'devices.quarantine_cleared' and meta->>'imei' = :'d3'),
          jsonb_build_object('imei', :'d3', 'accepted_iccid', false, 'attested_iccid', '89254000000000000032',
                             'previous_iccid', '89254000000000000031'),
          'without accept the unchecked expected ICCID is not audited');

select tap.throws_hint(format('select devices.clear_quarantine(%L, %L, true, %L)', :'super', :'d4', '89254000000000000041'), 'RD409', 'attestation_changed', 'accept with an expected ICCID on a tracker that never attested is refused');
select is((select sim_iccid from devices.devices where imei = :'d4'), '89254000000000000041'::text, 'the never-attested tracker keeps its ICCID');
select lives_ok(format('select devices.clear_quarantine(%L, %L)', :'super', :'d4'), 'a clear without accept needs no expected ICCID');

select * from finish();
