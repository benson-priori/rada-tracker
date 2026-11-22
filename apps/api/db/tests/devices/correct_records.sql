-- devices.correct_records: staff swap SIMs crossed at fitting and fix plates, guarded by the values the clerk read,
-- in one transaction with one audit row per tracker; everyone else is refused.
select plan(51);

select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('staff', 'ops') as gone \gset
update identity.users set status = 'disabled' where id = :'gone';
select tap.mk_user('owner_user') as owner \gset
select tap.mk_tenant('Crossed SIMs') as fleet \gset
select tap.luhn_imei('35400239580101') as a \gset
select tap.luhn_imei('35400239580102') as b \gset
select tap.luhn_imei('35400239580103') as c \gset
select tap.luhn_imei('35400239580104') as p \gset
\set s1 '89254000000000000101'
\set s2 '89254000000000000102'
\set s3 '89254000000000000103'
\set s4 '89254000000000000104'
select devices.add_to_stock(:'super', :'a', 'FMB150', :'s1', 'KDM 295M');
select devices.add_to_stock(:'super', :'b', 'FMB150', :'s2', 'KDA 123X');
select devices.add_to_stock(:'super', :'c', 'FMB150', :'s3');
select devices.add_to_stock(:'super', :'p', 'FMB140', null, 'KBZ 100A');
select devices.assign_to_fleet(:'super', :'a', :'fleet');
set role rada_listener;
select devices.attest_sim(:'a', :'s2');
select devices.attest_sim(:'b', :'s1');
reset role;
update devices.devices set quarantined = true where imei in (:'a', :'b');

create function pg_temp.call(p_actor uuid, p_corrections jsonb, p_reason text default 'SIMs crossed at fitting')
returns text language sql as $$
    select format('select * from devices.correct_records(%L, %L, %L)', p_actor, p_corrections, p_reason)
$$;
create function pg_temp.sim(p_imei text, p_expected text, p_to text) returns jsonb language sql as $$
    select jsonb_build_object('imei', p_imei, 'expected_sim_iccid', p_expected, 'sim_iccid', p_to)
$$;
create function pg_temp.plate(p_imei text, p_expected text, p_to text) returns jsonb language sql as $$
    select jsonb_build_object('imei', p_imei, 'expected_plate', p_expected, 'plate', p_to)
$$;
select jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2'), pg_temp.sim(:'b', :'s2', :'s1')) as swap \gset
select pg_temp.call(:'super', :'swap') as swap_sql \gset

select has_function('devices', 'correct_records', array['uuid', 'jsonb', 'text'], 'correct_records exists');
select ok(has_function_privilege('rada_api', 'devices.correct_records(uuid,jsonb,text)', 'execute'),
          'the api may call it');
set role rada_listener;
select throws_ok(:'swap_sql', '42501', null, 'the listener cannot correct records');
reset role;
set role rada_worker;
select throws_ok(:'swap_sql', '42501', null, 'the worker cannot correct records');
reset role;

select tap.throws_hint(pg_temp.call(gen_random_uuid(), :'swap'), 'RD403', 'actor_unknown', 'an unknown actor is refused');
select tap.throws_hint(pg_temp.call(:'gone', :'swap'), 'RD403', 'actor_disabled', 'a disabled staff user is refused');
select tap.throws_hint(pg_temp.call(:'owner', :'swap'), 'RD403', 'not_staff', 'an owner is not staff');
select tap.throws_hint(pg_temp.call(:'support', :'swap'), 'RD403', 'permission_denied',
                       'staff without inventory_edit cannot correct records');
select tap.throws_hint(pg_temp.call(:'support', '"no"', ''), 'RD403', 'permission_denied',
                       'the permission is checked before anything else');

select tap.throws_hint(pg_temp.call(:'super', :'swap', null), 'RD400', 'reason_invalid', 'a reason is required');
select tap.throws_hint(pg_temp.call(:'super', :'swap', '   '), 'RD400', 'reason_invalid', 'a blank reason is refused');
select tap.throws_hint(pg_temp.call(:'super', :'swap', repeat('x', 201)), 'RD400', 'reason_invalid',
                       'a reason over 200 characters is refused');

select tap.throws_hint(pg_temp.call(:'super', null), 'RD400', 'corrections_invalid', 'null corrections are refused');
select tap.throws_hint(pg_temp.call(:'super', pg_temp.sim(:'a', :'s1', :'s2')), 'RD400', 'corrections_invalid',
                       'one object, not an array, is refused');
select tap.throws_hint(pg_temp.call(:'super', '[]'), 'RD400', 'corrections_invalid', 'an empty array is refused');
select tap.throws_hint(pg_temp.call(:'super', (select jsonb_agg(pg_temp.plate(lpad(g::text, 15, '0'), null, 'KAA 001A'))
                                               from generate_series(1, 11) g)),
                       'RD400', 'corrections_invalid', 'more than 10 trackers are refused');
select tap.throws_hint(pg_temp.call(:'super', '["x"]'), 'RD400', 'corrections_invalid', 'an entry that is not an object');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2') - 'imei')),
                       'RD400', 'corrections_invalid', 'an entry without an imei');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2') || jsonb_build_object('imei', :'a'::bigint))),
                       'RD400', 'corrections_invalid', 'an imei that is not a string');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(jsonb_build_object('imei', :'a'))),
                       'RD400', 'corrections_invalid', 'an entry that changes nothing');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2') - 'expected_sim_iccid')),
                       'RD400', 'corrections_invalid', 'a SIM without the SIM that was read');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.plate(:'a', 'KDM 295M', 'KDM 296M')
                                                                || jsonb_build_object('expected_sim_iccid', :'s1'))),
                       'RD400', 'corrections_invalid', 'an expected SIM without a SIM to set');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2')
                                                                || jsonb_build_object('tenant_id', :'fleet'))),
                       'RD400', 'corrections_invalid', 'an unknown key, such as a tenant, is refused');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2')
                                                                || jsonb_build_object('sim_iccid', :'s2'::numeric))),
                       'RD400', 'corrections_invalid', 'a SIM that is a number, not a string');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2'), pg_temp.plate(:'a', 'KDM 295M', 'KDM 296M'))),
                       'RD400', 'corrections_invalid', 'a tracker named twice');

select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', '8925'))),
                       'RD400', 'iccid_invalid', 'a SIM to set that is not an ICCID');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1' || 'x', :'s2'))),
                       'RD400', 'iccid_invalid', 'an expected SIM that is not an ICCID');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.plate(:'a', 'KDM 295M', '-KDM 295M'))),
                       'RD400', 'plate_invalid', 'a plate starting with a dash');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.plate(:'a', 'KDM 295M', '   '))),
                       'RD400', 'plate_invalid', 'a blank plate (clearing one takes null)');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2'),
                                                                pg_temp.sim(tap.luhn_imei('35400239589999'), :'s2', :'s1'))),
                       'RD404', 'device_unknown', 'a tracker not in inventory');

select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2'), pg_temp.sim(:'b', :'s3', :'s1'))),
                       'RD409', 'records_changed', 'a SIM that is not the one the clerk read');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s2'), pg_temp.plate(:'b', 'KDA 124X', 'KDA 125X'))),
                       'RD409', 'records_changed', 'a plate that is not the one the clerk read');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s3'))),
                       'RD409', 'iccid_in_use', 'a SIM another tracker holds, outside the call');
select tap.throws_hint(pg_temp.call(:'super', jsonb_build_array(pg_temp.sim(:'a', :'s1', :'s4'), pg_temp.sim(:'b', :'s2', :'s4'))),
                       'RD409', 'iccid_in_use', 'one SIM given to two trackers');
select results_eq(format('select imei, sim_iccid, plate from devices.devices where imei in (%L, %L, %L, %L) order by imei',
                         :'a', :'b', :'c', :'p'),
                  format('values (%L, %L, %L), (%L, %L, %L), (%L, %L, null), (%L, null, %L)',
                         :'a', :'s1', 'KDM 295M', :'b', :'s2', 'KDA 123X', :'c', :'s3', :'p', 'KBZ 100A'),
                  'every refused call wrote nothing, not even the cleared SIMs');
select is((select count(*) from audit.log where what = 'devices.records_corrected'), 0::bigint,
          'no refused call is audited');

select results_eq(format('select imei, model, sim_iccid from devices.correct_records(%L, %L, %L)', :'super', :'swap',
                         '  SIMs crossed at fitting  '),
                  format('values (%L, %L, %L), (%L, %L, %L)', :'a', 'FMB150', :'s2', :'b', 'FMB150', :'s1'),
                  'the swap returns both trackers with the other SIM, in call order');
select results_eq(format($$select sim_iccid, plate, quarantined, attested_iccid, tenant_id from devices.devices
                           where imei in (%L, %L) order by imei$$, :'a', :'b'),
                  format('values (%L, %L, true, %L, %L::uuid), (%L, %L, true, %L, null)',
                         :'s2', 'KDM 295M', :'s2', :'fleet', :'s1', 'KDA 123X', :'s1'),
                  'the SIMs are swapped; plates, quarantine, attested SIMs and fleets stay');
select is((select count(*) from audit.log where what = 'devices.records_corrected' and actor = :'super'), 2::bigint,
          'one audit row per tracker, by the actor');
select is((select meta from audit.log where what = 'devices.records_corrected' and meta->>'imei' = :'a'),
          jsonb_build_object('imei', :'a', 'attested_iccid', :'s2', 'reason', 'SIMs crossed at fitting',
                             'batch', jsonb_build_array(:'a', :'b'), 'sim_iccid', jsonb_build_object('from', :'s1', 'to', :'s2')),
          'the audit row names the SIM before and after, the trimmed reason and the other tracker');
select is((select tenant from audit.log where what = 'devices.records_corrected' and meta->>'imei' = :'a'), :'fleet'::uuid,
          'a fleet tracker''s row is audited under its fleet');
select is((select tenant from audit.log where what = 'devices.records_corrected' and meta->>'imei' = :'b'), null::uuid,
          'a stock tracker''s row is audited under no fleet');

select lives_ok(pg_temp.call(:'super', :'swap'), 'repeating the swap after a lost reply succeeds');
select results_eq(format('select sim_iccid from devices.devices where imei in (%L, %L) order by imei', :'a', :'b'),
                  format('values (%L), (%L)', :'s2', :'s1'), 'the repeat leaves the swap as it was');
select is((select count(*) from audit.log where what = 'devices.records_corrected'), 2::bigint,
          'the repeat writes no audit row');

select is((select plate from devices.correct_records(:'ops', jsonb_build_array(pg_temp.plate(:'p', ' kbz   100a ', 'kbz 200b')),
                                                      'plate misread at intake')),
          'KBZ 200B', 'ops fix a plate, read and written as the plate rule spells it');
select is((select meta - 'batch' from audit.log where what = 'devices.records_corrected' and meta->>'imei' = :'p'),
          jsonb_build_object('imei', :'p', 'attested_iccid', null, 'reason', 'plate misread at intake',
                             'plate', jsonb_build_object('from', 'KBZ 100A', 'to', 'KBZ 200B')),
          'a plate fix audits only the plate');
select lives_ok(pg_temp.call(:'ops', jsonb_build_array(pg_temp.plate(:'p', 'KBZ 200B', null) || jsonb_build_object('expected_sim_iccid', null, 'sim_iccid', :'s4'),
                                                       pg_temp.sim(:'c', :'s3', null))),
                'one call clears a plate, gives a SIM to a tracker with none and takes one from another');
select results_eq(format('select imei, sim_iccid, plate from devices.devices where imei in (%L, %L) order by imei', :'c', :'p'),
                  format('values (%L, null, null), (%L, %L, null)', :'c', :'p', :'s4'), 'both trackers hold what was set');
select lives_ok(pg_temp.call(:'ops', jsonb_build_array(pg_temp.plate(:'p', 'ZZZ 999', null))),
                'a field already at its target passes whatever was read');
select is((select count(*) from audit.log where what = 'devices.records_corrected' and meta->>'imei' = :'p'), 2::bigint,
          'and writes no audit row');

select * from finish();
