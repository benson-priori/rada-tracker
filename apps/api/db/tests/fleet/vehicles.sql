-- fleet vehicles: plate normalisation and uniqueness, who may see which vehicle, the effective-dated payment
-- target with its cooling period, and the effective-dated device link.
select plan(53);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.luhn_imei('35400239581100') as d1 \gset
select tap.luhn_imei('35400239581200') as d2 \gset
select tap.luhn_imei('35400239581300') as d3 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 001A');
select tap.mk_device(:'d2', :'a', 'assigned', 'KDA 002A');
select tap.mk_device(:'d3', :'b', 'assigned', 'KDB 001B');

select (fleet.vehicle_create(:'owner_a', :'a', 'kda  001a ', 'Toyota Hiace')).id as v1 \gset
select is((fleet.vehicle_get(:'owner_a', :'a', :'v1')).plate, 'KDA 001A', 'the plate is normalised to upper case and single spaces');
select tap.throws_hint(format('select fleet.vehicle_create(%L, %L, %L, null)', :'owner_a', :'a', 'KDA 001A'),
                       'RD409', 'plate_in_use', 'a plate belongs to one vehicle');
select tap.throws_hint(format('select fleet.vehicle_create(%L, %L, %L, null)', :'owner_a', :'a', 'X'),
                       'RD400', 'plate_invalid', 'a one-character plate is refused');
select tap.throws_hint(format('select fleet.vehicle_create(%L, %L, %L, null)', :'member_a', :'a', 'KDA 009Z'),
                       'RD403', 'permission_denied', 'a member cannot add a vehicle');

select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset
select is((fleet.vehicle_get(:'member_a', :'a', :'v1')).plate, 'KDA 001A', 'a scoped member reads a plate in scope');
select tap.throws_hint(format('select fleet.vehicle_get(%L, %L, %L)', :'member_a', :'a', :'v2'),
                       'RD404', 'vehicle_not_found', 'a scoped member cannot read a plate outside the scope');
select tap.throws_hint(format('select fleet.vehicle_get(%L, %L, %L)', :'owner_b', :'b', :'v1'),
                       'RD404', 'vehicle_not_found', 'another tenant learns nothing about the vehicle');
select is((select count(*) from fleet.vehicles_list(:'owner_a', :'a')), 2::bigint, 'the owner sees both vehicles');
select is((select count(*) from fleet.vehicles_list(:'member_a', :'a')), 1::bigint, 'the scoped member sees one');
select is((select count(*) from fleet.vehicles_list(:'owner_a', :'a', '{"q": "kda 002"}')), 1::bigint,
          'the q filter normalises the plate');
select is((select count(*) from fleet.vehicles_list(:'owner_a', :'a', '{"q": "002"}')), 1::bigint,
          'q finds any part of the plate, not only its start');
select is((select count(*) from fleet.vehicles_list(:'owner_a', :'a', '{"q": "kda002a"}')), 1::bigint,
          'q ignores the spaces in a plate');
select is((select count(*) from fleet.vehicles_list(:'owner_a', :'a', '{"q": "%"}')), 0::bigint,
          'a percent sign in q is literal text, not a wildcard');
select is((select plate from fleet.vehicles_list(:'owner_a', :'a', '{"limit": 1, "offset": 1}')), 'KDA 002A',
          'the second page holds the next plate');
select is((select count(*) from fleet.vehicles_list(:'owner_a', :'a', '{"offset": 2}')), 0::bigint,
          'a page past the end is empty');
select is((select count(*) from fleet.vehicles_list(:'member_a', :'a', '{"offset": 1}')), 0::bigint,
          'paging never reaches past a member''s scope');
select tap.throws_hint(format('select * from fleet.vehicles_list(%L, %L, %L)', :'owner_a', :'a', '{"nope": 1}'),
                       'RD400', 'filter_invalid', 'an unknown filter key is refused');
select tap.throws_hint(format('select * from fleet.vehicles_list(%L, %L, %L)', :'owner_a', :'a', '{"limit": "x"}'),
                       'RD400', 'filter_invalid', 'a mistyped limit is refused, not cast');
select tap.throws_hint(format('select * from fleet.vehicles_list(%L, %L, %L)', :'owner_a', :'a', '{"offset": -1}'),
                       'RD400', 'filter_invalid', 'a negative offset is refused');
select tap.throws_hint(format('select * from fleet.vehicles_list(%L, %L, %L)', :'owner_a', :'a', '{"offset": 1.5}'),
                       'RD400', 'filter_invalid', 'a fractional offset is refused');
select tap.throws_hint(format('select * from fleet.vehicles_list(%L, %L, %L)', :'owner_a', :'a', '{"offset": "1"}'),
                       'RD400', 'filter_invalid', 'a text offset is refused');
select is(fleet.vehicles_count(:'owner_a', :'a'), 2::bigint, 'the owner counts both vehicles');
select is(fleet.vehicles_count(:'owner_a', :'a'), 2::bigint, 'counting again changes nothing');
select is(fleet.vehicles_count(:'member_a', :'a'), 1::bigint, 'a scoped member counts only the plates in scope');
select is(fleet.vehicles_count(:'owner_a', :'a', '{"q": "002"}'), 1::bigint, 'the count follows the search');
select is(fleet.vehicles_count(:'owner_a', :'a', '{"limit": 1, "offset": 1}'), 2::bigint,
          'the count ignores which page was asked for');
select tap.throws_hint(format('select fleet.vehicles_count(%L, %L)', :'owner_b', :'a'),
                       'RD403', 'not_a_member', 'another fleet cannot count these vehicles');
select tap.throws_hint(format('select fleet.vehicles_count(%L, %L, %L)', :'owner_a', :'a', '{"nope": 1}'),
                       'RD400', 'filter_invalid', 'the count refuses a filter the list would refuse');

select is((fleet.vehicle_update(:'owner_a', :'a', :'v2', 'Nissan Caravan', 14)).seats, 14, 'the model and seats are updated');
select tap.throws_hint(format('select fleet.vehicle_update(%L, %L, %L, null, 200)', :'owner_a', :'a', :'v2'),
                       'RD400', 'seats_invalid', 'a 200-seat matatu is refused');
select is((fleet.vehicle_update(:'owner_a', :'a', :'v2', null, 16)).model, 'Nissan Caravan',
          'a field left out keeps its value');
select is((fleet.vehicle_update(:'owner_a', :'a', :'v2', p_clear => array['seats'])).seats, null::integer,
          'a field named in p_clear is emptied, so a wrong value can be taken back out');
select tap.throws_hint(format('select fleet.vehicle_update(%L, %L, %L, null, 12, %L)', :'owner_a', :'a', :'v2', '{seats}'),
                       'RD400', 'clear_invalid', 'a field both set and cleared is refused');
select tap.throws_hint(format('select fleet.vehicle_update(%L, %L, %L, null, null, %L)', :'owner_a', :'a', :'v2', '{plate}'),
                       'RD400', 'clear_invalid', 'only model and seats can be cleared');
select tap.throws_hint(format('select fleet.vehicle_update(%L, %L, %L, %L)', :'owner_a', :'a', :'v2', ' '),
                       'RD400', 'model_invalid', 'a blank model is refused rather than read as a clear');

select is((fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'till', '174379')).kind, 'till',
          'a till target is set');
select is((fleet.payment_target_current(:'owner_a', :'a', :'v1')).till, '174379', 'and is the one in force');
select is((fleet.vehicle_get(:'owner_a', :'a', :'v1')).payment_target_ref, '174379', 'the vehicle row carries it');
select is((fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'till', '174379')).id,
          (fleet.payment_target_current(:'owner_a', :'a', :'v1')).id, 'setting the same target again is a no-op');
select tap.throws_hint(format('select * from fleet.vehicle_set_payment_target(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'v2', 'till', '174379'),
                       'RD409', 'target_in_use', 'two vehicles cannot share a till');
select tap.throws_hint(format('select * from fleet.vehicle_set_payment_target(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'v2', 'till', '12'),
                       'RD400', 'target_invalid', 'a two-digit till is refused');
select is((fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'paybill', null, '400200', 'KDA001A')).account_ref,
          'KDA001A', 'a paybill target replaces the till');
select is((select count(*) from fleet.payment_targets_list(:'owner_a', :'a', :'v1')), 1::bigint,
          'a target replaced in the same instant is dropped, not kept as a zero-length window');
update fleet.vehicle_payment_targets set effective_from = now() - interval '1 day'
where vehicle_id = :'v1' and effective_to is null;
select is((fleet.vehicle_set_payment_target(:'owner_a', :'a', :'v1', 'till', '174379')).till, '174379',
          'the owner can go back to the till');
select is((select count(*) from fleet.payment_targets_list(:'owner_a', :'a', :'v1')), 2::bigint,
          'a target that was in force for real stays in the history');
select is((select count(*) from fleet.payment_targets_list(:'owner_a', :'a', :'v1') t where t.effective_to is not null),
          1::bigint, 'with its window closed at the instant the new one opened');
update identity.users set cooling_until = now() + interval '1 hour' where id = :'owner_a';
select tap.throws_hint(format('select * from fleet.vehicle_set_payment_target(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'v2', 'till', '555666'),
                       'RD403', 'cooling_period', 'the till cannot change during the cooling period');
update identity.users set cooling_until = null where id = :'owner_a';

select is((fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1')).imei, :'d1', 'a device is linked to a vehicle');
select is((fleet.vehicle_get(:'owner_a', :'a', :'v1')).current_imei, :'d1', 'the vehicle row carries the device');
select tap.throws_hint(format('select * from fleet.vehicle_link_device(%L, %L, %L, %L)', :'owner_a', :'a', :'v2', :'d1'),
                       'RD409', 'device_in_use', 'a device is on one vehicle at a time');
select tap.throws_hint(format('select * from fleet.vehicle_link_device(%L, %L, %L, %L)', :'owner_a', :'a', :'v2', :'d3'),
                       'RD404', 'device_not_found', 'a device of another tenant is not linkable');
select ok(fleet.vehicle_unlink_device(:'owner_a', :'a', :'v1'), 'the device can be taken off');
select ok(not fleet.vehicle_unlink_device(:'owner_a', :'a', :'v1'), 'unlinking twice is false');

select * from finish();
