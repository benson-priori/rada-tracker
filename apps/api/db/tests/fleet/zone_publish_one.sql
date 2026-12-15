-- An area named from the phone: live at once as the next version, a place where trips start and end unless vehicles
-- sleep there, safe from a draft left open on the web and from the worker's automatic zones, and safe to send twice.
select plan(27);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset

\set name_it 'select * from fleet.zone_publish_one(%L, %L, %L, %s, %s, %s, %s)'

select tap.throws_hint(format(:'name_it', :'member_a', :'a', 'Yard', -1.2, 36.9, 100, 'false'),
                       'RD403', 'permission_denied', 'a member without zones_edit names nothing');
select tap.throws_hint(format(:'name_it', :'owner_b', :'a', 'Yard', -1.2, 36.9, 100, 'false'),
                       'RD403', 'not_a_member', 'nor does the owner of another fleet');
select tap.throws_hint(format(:'name_it', :'owner_a', :'a', 'Yard', -1.2, 36.9, 5, 'false'),
                       'RD400', 'zone_invalid', 'an area keeps the radius rule of every zone');
select tap.throws_hint(format(:'name_it', :'owner_a', :'a', '  ', -1.2, 36.9, 100, 'false'),
                       'RD400', 'zone_invalid', 'and needs a name');
select tap.throws_hint(format(:'name_it', :'owner_a', :'a', 'Yard', -1.2, 36.9, 100, 'true'),
                       'RD409', 'main_zone_required', 'a fleet whose only place is its night yard could never end a trip');
select is((select count(*) from fleet.zone_sets where tenant_id = :'a'), 0::bigint, 'a refusal leaves no zone set');

select is((select row(name, radius_m, main)::text
           from fleet.zone_publish_one(:'owner_a', :'a', ' Githurai Stage ', -1.2000, 36.9200, 300)),
          '("Githurai Stage",300,t)', 'a first area is a place where trips start and end');
select is((select row(version, zones, status)::text from fleet.zone_set_current(:'owner_a', :'a')), '(1,1,published)',
          'and is live at once as version 1');
select is((select payload ->> 'origin' from core.events where type = 'fleet.zone_set_published'), 'owner',
          'announced as the owner''s publish');
select is((select row(meta ->> 'name', meta ->> 'main')::text from audit.log
           where what = 'fleet.zone_set_published' and tenant = :'a'), '("Githurai Stage",true)', 'and audited by name');

\set depot '{"key": "cell:250:-4600:147800", "name": "Depot", "lat": -1.1500, "lon": 36.9500, "radius_m": 200, "main": true}'
\set kahawa '{"key": "cell:250:-4700:147700", "name": "Kahawa", "lat": -1.1750, "lon": 36.9250, "radius_m": 150, "main": true}'
select format('[{"vehicle_id": "%s", "spots": [{"lat": -1.1501, "lon": 36.9501, "radius_m": 50}]}]', :'v1') as night \gset
select format('[%s, %s]', :'depot', :'kahawa') as learned \gset
select is((select row(version, zones, demoted)::text from fleet.zone_set_auto_publish(:'a', :'learned', '{}', :'night')),
          '(2,3,1)', 'the worker adds what it learned to the named area');

select tap.throws_hint(format(:'name_it', :'owner_a', :'a', 'githurai stage', -1.3, 36.8, 100, 'false'),
                       'RD409', 'zone_name_taken', 'a name in use is refused in any case');
select tap.throws_hint(format(:'name_it', :'owner_a', :'a', 'Kahawa', -1.3, 36.8, 100, 'false'),
                       'RD409', 'zone_name_taken', 'an automatic zone elsewhere keeps its name too');
select is((select name from fleet.zone_publish_one(:'owner_a', :'a', 'Kahawa', -1.1751, 36.9251, 200, false)), 'Kahawa',
          'but the area around it may take that name');
select is((select string_agg(name, ', ' order by name) from fleet.zones_list(:'owner_a', :'a')),
          'Depot, Githurai Stage, Kahawa', 'and replaces it instead of standing beside it');
select is((select version from fleet.zone_set_for_engine(:'a')), 3, 'the engine reads the new version');

select (fleet.zone_set_create(:'owner_a', :'a')).id as draft \gset
select fleet.zone_upsert(:'owner_a', :'a', null, 'Not Ready', -1.3000, 36.8000, 100, true);
select is((select main from fleet.zone_publish_one(:'owner_a', :'a', 'Home Yard', -1.1502, 36.9502, 150)), false,
          'nobody said whether vehicles sleep there, and one does, so trips do not end there');
select is((select string_agg(name, ', ' order by name) from fleet.zones_list(:'owner_a', :'a')),
          'Githurai Stage, Home Yard, Kahawa', 'the draft left open is not published with it');
select is((select row(id, status)::text from fleet.zone_set_current(:'owner_a', :'a', true)), format('(%s,draft)', :'draft'),
          'and stays open');
select tap.throws_hint(format(:'name_it', :'owner_a', :'a', 'Not ready', -1.31, 36.81, 100, 'false'),
                       'RD409', 'zone_name_taken', 'a name waiting in the draft is taken');
select is((fleet.zone_set_publish(:'owner_a', :'a')).version, 5, 'publishing the draft later takes the next version');
select is((select string_agg(name, ', ' order by name) from fleet.zones_list(:'owner_a', :'a')),
          'Githurai Stage, Home Yard, Kahawa, Not Ready', 'and keeps the area named in between');

select (fleet.zone_publish_one(:'owner_a', :'a', 'Night Stage', -1.1503, 36.9530, 120, false)).id as night_stage \gset
select is((select main from fleet.zones where id = :'night_stage'), true, 'the owner''s own answer about the night wins');
select is((fleet.zone_publish_one(:'owner_a', :'a', 'Night Stage', -1.1503, 36.9530, 120, false)).id, :'night_stage'::uuid,
          'sending the same area again returns the one already there');
select is((select version from fleet.zone_set_for_engine(:'a')), 6, 'and publishes nothing');
select is((select row(version, published)::text from fleet.zone_set_auto_publish(:'a', :'learned', '{}', :'night')), '(6,f)',
          'the worker''s next publish leaves every named area as it is');
select is((select count(*) from fleet.zones_list(:'owner_b', :'b')), 0::bigint, 'the other fleet has none of it');

select * from finish();
