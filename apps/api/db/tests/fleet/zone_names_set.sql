-- A place's names changed from the phone: live at once, the other names kept, only the names changed, safe to send
-- twice, refused when somebody else renamed it first, and kept by the draft, the worker's publish and the routes.
select plan(35);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset

\set rename_it 'select * from fleet.zone_names_set(%L, %L, %L, %L, %L)'

select (fleet.zone_publish_one(:'owner_a', :'a', 'Githurai 44', -1.2000, 36.9200, 300, false)).id as g1 \gset
select (fleet.zone_publish_one(:'owner_b', :'b', 'Theirs', -1.2000, 36.9200, 300, false)).id as theirs \gset

select tap.throws_hint(format(:'rename_it', :'member_a', :'a', :'g1', 'Roundabout', '{}'),
                       'RD403', 'permission_denied', 'a member without zones_edit renames nothing');
select tap.throws_hint(format(:'rename_it', :'owner_b', :'a', :'g1', 'Roundabout', '{}'),
                       'RD403', 'not_a_member', 'nor does the owner of another fleet');
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'theirs', 'Roundabout', '{}'),
                       'RD404', 'zone_not_found', 'a place of another fleet is not found');
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'g1', '  ', '{}'),
                       'RD400', 'name_invalid', 'a blank name is refused');
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'g1', 'Roundabout', array['A', ' ']),
                       'RD400', 'aliases_invalid', 'and a blank other name');
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'g1', 'Roundabout',
                              (select array_agg('Name ' || i) from generate_series(1, 11) i)),
                       'RD400', 'aliases_invalid', 'a place has at most 10 other names');

select is((select row(name, aliases, lat, lon, radius_m, main)::text
           from fleet.zone_names_set(:'owner_a', :'a', :'g1', ' Roundabout ', array['Githurai 44', 'roundabout'])),
          '(Roundabout,"{""Githurai 44""}",-1.2,36.92,300,t)', 'only the names change, and the old one is kept');
select is((select row(version, zones)::text from fleet.zone_set_current(:'owner_a', :'a')), '(2,1)',
          'it is live at once as the next version');
select is((select row(meta ->> 'from', meta ->> 'name', meta -> 'aliases')::text from audit.log
           where what = 'fleet.zone_set_published' and tenant = :'a' and meta ? 'renamed'),
          '("Githurai 44",Roundabout,"[""Githurai 44""]")', 'and audited with both names');
select is((select zones -> 0 -> 'aliases' from fleet.zone_set_for_engine(:'a')), '["Githurai 44"]'::jsonb,
          'the trip engine reads the other names');
select is((select row(name, version)::text
           from fleet.zone_names_set(:'owner_a', :'a', :'g1', 'Roundabout', array['Githurai 44']),
                fleet.zone_set_current(:'owner_a', :'a')), '(Roundabout,2)',
          'the same call again answers the same and publishes nothing');
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'g1', 'Circle', '{}'),
                       'RD409', 'zone_names_changed', 'a name chosen over names already replaced is refused');

select fleet.zone_publish_one(:'owner_a', :'a', 'Kasarani', -1.2300, 36.9000, 200, false);
select id as g3 from fleet.zones_list(:'owner_a', :'a') where name = 'Roundabout' \gset
select id as k3 from fleet.zones_list(:'owner_a', :'a') where name = 'Kasarani' \gset
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'k3', 'githurai 44', '{}'),
                       'RD409', 'zone_name_taken', 'an other name of a place elsewhere is taken, in any case');
select throws_like(format(:'rename_it', :'owner_a', :'a', :'k3', 'Mwiki', array['roundabout']),
                   '%"Roundabout"%', 'and the refusal says which place has it');
select tap.throws_hint(format('select fleet.zone_publish_one(%L, %L, %L, -1.3, 36.8, 100, false)', :'owner_a', :'a',
                              'GITHURAI 44'),
                       'RD409', 'zone_name_taken', 'a new area may not take an other name either');
select is((select row(name, aliases)::text from fleet.zone_names_set(:'owner_a', :'a', :'k3', 'Kasarani', array['Seasons'])),
          '(Kasarani,{Seasons})', 'a place may keep its name and gain an other one');
select is((select name from fleet.zone_names_set(:'owner_a', :'a', :'g3', 'Githurai 44', array['Roundabout'])),
          'Githurai 44', 'an id from an older version still finds its place when its names are the ones seen');

\set depot '{"key": "cell:250:-4600:147800", "name": "Depot", "lat": -1.1500, "lon": 36.9500, "radius_m": 200, "main": true}'
\set kahawa '{"key": "cell:250:-4700:147700", "name": "Kahawa", "lat": -1.1750, "lon": 36.9250, "radius_m": 150, "main": true}'
select format('[{"vehicle_id": "%s", "spots": [{"lat": -1.1501, "lon": 36.9501, "radius_m": 50}]}]', :'v1') as night \gset
select format('[%s, %s]', :'depot', :'kahawa') as learned \gset
select version as v_auto from fleet.zone_set_auto_publish(:'a', :'learned', '{}', :'night') \gset
select id as gi from fleet.zones_list(:'owner_a', :'a') where name = 'Githurai 44' \gset
select id as ka from fleet.zones_list(:'owner_a', :'a') where name = 'Kahawa' \gset
select id as de from fleet.zones_list(:'owner_a', :'a') where name = 'Depot' \gset
select is((select count(*) from fleet.zone_routes_auto_publish(:'a', :v_auto, jsonb_build_array(jsonb_build_object(
              'origin', :'gi', 'destination', :'ka', 'confidence', 0.9, 'trips_seen', 5, 'days_seen', 3,
              'vehicles_seen', 1, 'checkpoints', '[{"lat": -1.19, "lon": 36.92}, {"lat": -1.18, "lon": 36.92}]'::jsonb)))
           where published), 1::bigint, 'a route is learned between a drawn place and an automatic one');
select is((select string_agg(name || aliases::text, ' ' order by name) from fleet.zones_list(:'owner_a', :'a')),
          'Depot{} Githurai 44{Roundabout} Kahawa{} Kasarani{Seasons}', 'the learned routes keep every other name');

select (fleet.zone_set_create(:'owner_a', :'a')).id as draft \gset
select (fleet.zone_upsert(:'owner_a', :'a', null, 'Not Ready', -1.3000, 36.8000, 100, true)).id as not_ready \gset
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'not_ready', 'Ready', '{}'),
                       'RD404', 'zone_not_found', 'a place only in the draft is renamed in the draft');
select id as ka from fleet.zones_list(:'owner_a', :'a') where name = 'Kahawa' \gset
select id as gi from fleet.zones_list(:'owner_a', :'a') where name = 'Githurai 44' \gset
select id as de from fleet.zones_list(:'owner_a', :'a') where name = 'Depot' \gset
select tap.throws_hint(format(:'rename_it', :'owner_a', :'a', :'ka', 'not ready', '{}'),
                       'RD409', 'zone_name_taken', 'a name waiting in the draft is taken');
select is((select name from fleet.zone_names_set(:'owner_a', :'a', :'ka', 'Wendani', array['Kahawa'])), 'Wendani',
          'an automatic place is renamed too');
select is((select name from fleet.zone_names_set(:'owner_a', :'a', :'gi', 'Mataa', array['Githurai 44'])), 'Mataa',
          'and a drawn one that routes start at');
select is((select row(o.name, d.name)::text from fleet.zone_routes r
           join fleet.zones o on o.id = r.origin_zone join fleet.zones d on d.id = r.destination_zone
           where r.zone_set_id = (fleet.zone_set_current(:'owner_a', :'a')).id), '(Mataa,Wendani)',
          'the route between them is carried across both renames');
select is((select row(name, main)::text from fleet.zone_names_set(:'owner_a', :'a', :'de', 'Home Yard', '{}')),
          '("Home Yard",f)', 'a place where a vehicle sleeps still ends no trip');
select is((select kind from fleet.zones where zone_set_id = (fleet.zone_set_current(:'owner_a', :'a')).id
                                          and name = 'Home Yard'), 'night', 'and is still a night spot');
select is((select string_agg(name || aliases::text, ' ' order by name) from fleet.zones_list(:'owner_a', :'a', :'draft')),
          'Home Yard{} Kasarani{Seasons} Mataa{"Githurai 44"} Not Ready{} Wendani{Kahawa}',
          'the draft left open takes the same names and is not published');

select version as before from fleet.zone_set_current(:'owner_a', :'a') \gset
select is((select published from fleet.zone_set_auto_publish(:'a', :'learned', '{}', :'night')), false,
          'the worker''s next publish keeps every name');
select is((select version from fleet.zone_set_current(:'owner_a', :'a')), :before, 'so nothing new is published');
select is((select row(zones)::text from fleet.zone_set_publish(:'owner_a', :'a')), '(5)', 'publishing the draft later works');
select is((select string_agg(name || aliases::text, ' ' order by name) from fleet.zones_list(:'owner_a', :'a')),
          'Home Yard{} Kasarani{Seasons} Mataa{"Githurai 44"} Not Ready{} Wendani{Kahawa}', 'and keeps them all');

\set near '{"key": "cell:250:-4650:147750", "name": "Githurai 44", "lat": -1.1600, "lon": 36.9300, "radius_m": 100, "main": true}'
select format('[%s, %s, %s]', :'depot', :'kahawa', :'near') as learned2 \gset
select zone_set_id as latest from fleet.zone_set_auto_publish(:'a', :'learned2', '{}', :'night') \gset
select is((select name from fleet.zones where zone_set_id = :'latest' and name like 'Githurai%'), 'Githurai 44 2',
          'a place learned later does not take an other name as its own');

select (fleet.zone_set_create(:'owner_a', :'a')).id as draft \gset
select id as d_mataa from fleet.zones_list(:'owner_a', :'a', :'draft') where name = 'Mataa' \gset
select is((select row(name, aliases)::text from fleet.zone_upsert(:'owner_a', :'a', :'d_mataa', 'Githurai 44', -1.2, 36.92, 300)),
          '("Githurai 44",{})', 'a name typed on the web that was an other name stops being one');
select id as mataa from fleet.zones_list(:'owner_a', :'a') where name = 'Mataa' \gset
select is((select name from fleet.zone_names_set(:'owner_a', :'a', :'mataa', 'Mataa Stage', array['Githurai 44'])),
          'Mataa Stage', 'a place the draft renamed may still be renamed from the phone');
select is((select name from fleet.zones where id = :'d_mataa'), 'Githurai 44', 'and the draft keeps its own name for it');

select * from finish();
