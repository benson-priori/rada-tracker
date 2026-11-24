-- Automatic zones: the stage catalogue staff load, the worker's publish of what it learned, the owner's removals and
-- edits that the next automatic publish never undoes, the night spot that is never a terminus, and the SMS hold.
select plan(62);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.luhn_imei('35400239591200') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 001A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDB 001B', null)).id as vb \gset

\set meta '{"title": "Nairobi stages", "licence": "CC0-1.0", "attribution": "Digital Matatus", "data_date": "2019-01-01"}'
\set stages '[{"id": "S1", "name": " Kencom ", "lat": -1.2864, "lon": 36.8237, "radius_m": 60}, {"id": "S2", "name": "Odeon", "lat": -1.2833, "lon": 36.8260, "radius_m": 60}, {"id": "S3", "name": "Railways", "lat": -1.2900, "lon": 36.8280, "radius_m": 80}]'
\set routes '[{"id": "R1", "name": "Town - Railways", "short_name": "1", "direction_id": 0, "stages": ["S1", "S2", "S3"]}]'

select tap.throws_hint(format('select * from fleet.stage_catalogue_load(%L, %L, %L, %L, %L)', :'support', 'nbo', :'meta', :'stages', :'routes'),
                       'RD403', 'permission_denied', 'support cannot load a stage catalogue');
select tap.throws_hint(format('select * from fleet.stage_catalogue_load(%L, %L, %L, %L, %L)', :'ops', 'nbo',
                              '{"title": "x", "licence": "CC0", "attribution": "x", "data_date": "2019-02-30"}', :'stages', :'routes'),
                       'RD400', 'catalogue_invalid', 'a data_date that is no date is refused');
select tap.throws_hint(format('select * from fleet.stage_catalogue_load(%L, %L, %L, %L, %L)', :'ops', 'nbo', :'meta',
                              '[{"id": "S1", "name": "Kencom", "lat": "-1.28", "lon": 36.82, "radius_m": 60}]', '[]'),
                       'RD400', 'stages_invalid', 'a latitude given as a string is refused, not cast');
select tap.throws_hint(format('select * from fleet.stage_catalogue_load(%L, %L, %L, %L, %L)', :'ops', 'nbo', :'meta',
                              '[{"id": "S1", "name": "Kencom", "lat": -1.28, "lon": 36.82, "radius_m": 1e400}]', '[]'),
                       'RD400', 'stages_invalid', 'a huge radius is refused, not cast');
select tap.throws_hint(format('select * from fleet.stage_catalogue_load(%L, %L, %L, %L, %L)', :'ops', 'nbo', :'meta', :'stages',
                              '[{"id": "R1", "name": "Town", "stages": ["S1", "S9"]}]'),
                       'RD400', 'routes_invalid', 'a route naming a stage outside the load is refused');
select is((select count(*) from fleet.stage_catalogues), 0::bigint, 'and a refused load writes nothing');

select is((select row(stages, routes, retired)::text from fleet.stage_catalogue_load(:'ops', 'nbo', :'meta', :'stages', :'routes')),
          '(3,1,0)', 'ops loads a catalogue of three stages and one route');
select is((select string_agg(stop_id || '=' || name, ' ') from fleet.stage_stops_list('nbo')), 'S1=Kencom S2=Odeon S3=Railways',
          'the stages are read back by id, their names trimmed');
select is((select stops from fleet.stage_routes_list('nbo')), array['S1', 'S2', 'S3'], 'a route keeps its stages in order');
select is((select row(stages, routes, retired)::text
           from fleet.stage_catalogue_load(:'ops', 'nbo', :'meta', (:'stages')::jsonb - 2, '[]')),
          '(2,0,2)', 'a reload without S3 and the route retires both');
select is((select count(*) from fleet.stage_stops where catalogue = 'nbo'), 3::bigint, 'a retired stage is kept, inactive');
select is((select meta ->> 'retired' from audit.log where what = 'fleet.stage_catalogue_loaded' and tenant is null
           order by id desc limit 1), '2', 'each load is audited with its counts and no tenant');
select is((select key || ' ' || licence from fleet.stage_catalogues_list()), 'nbo CC0-1.0', 'the catalogue is listed');

\set depot '{"key": "cell:250:-4600:147800", "name": "Depot", "lat": -1.1500, "lon": 36.9500, "radius_m": 200, "main": true}'
\set kencom '{"key": "stop:nbo:S1", "name": "Kencom", "lat": -1.2864, "lon": 36.8237, "radius_m": 60, "main": true}'
\set odeon '{"key": "stop:nbo:S2", "name": "Odeon", "lat": -1.2833, "lon": 36.8260, "radius_m": 60, "main": false}'
\set kahawa '{"key": "cell:250:-4700:147700", "name": "Kahawa", "lat": -1.1750, "lon": 36.9250, "radius_m": 150, "main": false}'
select format('[{"vehicle_id": "%s", "spots": [{"lat": -1.1501, "lon": 36.9501, "radius_m": 50}]}]', :'v1') as night \gset
select format('[%s, %s, %s]', :'kencom', :'odeon', :'depot') as three \gset

select tap.throws_hint(format('select * from fleet.zone_set_auto_publish(%L, %L, %L, %L)', :'a',
                              format('[%s]', replace(:'kencom', 'S1', 'S3')), '{}', '[]'),
                       'RD400', 'zones_invalid', 'a key naming a retired stage is refused');
select tap.throws_hint(format('select * from fleet.zone_set_auto_publish(%L, %L, %L, %L)', :'a',
                              format('[%s]', replace(:'kencom', 'stop:nbo:S1', 'stop:NBO:S1')), '{}', '[]'),
                       'RD400', 'zones_invalid', 'a key out of the documented shape is refused');
select tap.throws_hint(format('select * from fleet.zone_set_auto_publish(%L, %L, %L, %L)', :'a', :'three',
                              '{stop:nbo:S2}', '[]'),
                       'RD400', 'zones_invalid', 'a key cannot be both seen and retired');
select tap.throws_hint(format('select * from fleet.zone_set_auto_publish(%L, %L, %L, %L)', :'a', :'three', '{}',
                              format('[{"vehicle_id": "%s", "spots": []}]', :'vb')),
                       'RD404', 'vehicle_not_found', 'night spots for another tenant''s vehicle are refused');
select tap.throws_hint(format('select * from fleet.zone_set_auto_publish(%L, %L, %L, %L)', gen_random_uuid(), :'three', '{}', '[]'),
                       'RD404', 'tenant_not_found', 'an unknown tenant is refused');
update tenancy.tenants set status = 'suspended' where id = :'b';
select tap.throws_hint(format('select * from fleet.zone_set_auto_publish(%L, %L, %L, %L)', :'b', :'three', '{}', '[]'),
                       'RD404', 'tenant_not_found', 'and so is a suspended one');
update tenancy.tenants set status = 'active' where id = :'b';
select tap.throws_hint(format('select * from fleet.zone_set_auto_publish(%L, %L, %L, %L)', :'a', format('[%s, %s]', :'odeon', :'depot'),
                              '{}', :'night'),
                       'RD409', 'main_zone_required', 'a set whose only terminus is the night spot is not published');
select is((select count(*) from fleet.auto_zones), 0::bigint, 'and the refused call kept nothing of its layer');

select is((select row(version, published, zones, main, demoted)::text
           from fleet.zone_set_auto_publish(:'a', :'three', '{}', :'night')),
          '(1,t,3,1,1)', 'the first automatic set is version 1 with the night spot demoted');
select is((select origin || ' ' || coalesce(created_by::text, 'system') from fleet.zone_sets where tenant_id = :'a'),
          'auto system', 'it is the system''s, with no creator');
select is((select string_agg(name || ':' || main, ' ' order by name) from fleet.zones z
           join fleet.zone_sets s on s.id = z.zone_set_id where s.tenant_id = :'a'),
          'Depot:false Kencom:true Odeon:false', 'the depot where the vehicle sleeps is an ordinary zone');
select is((select payload ->> 'origin' from core.events where type = 'fleet.zone_set_published'),
          'auto', 'the publish is announced on the outbox as automatic');
select is((select meta ->> 'demoted' from audit.log where what = 'fleet.zone_set_auto_published' and tenant = :'a'),
          '1', 'and audited');
select is((select row(version, published)::text from fleet.zone_set_auto_publish(:'a', :'three', '{}', :'night')),
          '(1,f)', 'the same evidence again publishes nothing');
select is((select count(*) from fleet.zone_sets where tenant_id = :'a'), 1::bigint, 'and keeps no extra set');

select (fleet.zone_set_create(:'owner_a', :'a')).id as draft \gset
select is((select based_on from fleet.zone_sets where id = :'draft'),
          (select id from fleet.zone_sets where tenant_id = :'a' and status = 'published'),
          'the owner''s draft records the set it was copied from');
select is((select count(*) from fleet.zones where zone_set_id = :'draft' and auto_key is not null), 3::bigint,
          'with the automatic keys copied');
select ok(fleet.zone_delete(:'owner_a', :'a', (select id from fleet.zones where zone_set_id = :'draft' and auto_key = 'stop:nbo:S2')),
          'the owner removes Odeon');
select is((fleet.zone_upsert(:'owner_a', :'a', (select id from fleet.zones where zone_set_id = :'draft' and auto_key = 'stop:nbo:S1'),
                             'Kencom Stage', -1.2864, 36.8237, 60, true)).name, 'Kencom Stage', 'and renames Kencom');
select is((fleet.zone_upsert(:'owner_a', :'a', null, 'Yard', -1.3000, 36.7000, 100)).name, 'Yard', 'and adds a zone of their own');
select is((fleet.zone_set_publish(:'owner_a', :'a')).version, 2, 'the owner publishes version 2');
select is((select string_agg(auto_key || '=' || kind, ' ' order by auto_key) from fleet.zone_overrides where tenant_id = :'a'),
          'stop:nbo:S1=edited stop:nbo:S2=removed', 'the removal and the rename are recorded as the owner''s');
select is((select string_agg(auto_key || '=' || coalesce(override, '-'), ' ' order by auto_key) from fleet.auto_zones_list(:'a')),
          'cell:250:-4600:147800=- stop:nbo:S1=edited stop:nbo:S2=removed', 'and the worker reads them with its layer');
select is((select string_agg(auto_key || '=' || name, ' ' order by auto_key) from fleet.auto_zones_list(:'a')),
          'cell:250:-4600:147800=Depot stop:nbo:S1=Kencom stop:nbo:S2=Odeon',
          'each key with the name the layer gave it, not the owner''s');

select is((select row(version, published)::text from fleet.zone_set_auto_publish(:'a', :'three', '{}', :'night')),
          '(2,f)', 'seeing Odeon and Kencom again changes nothing the owner decided');
select is((select row(version, published, zones)::text
           from fleet.zone_set_auto_publish(:'a', format('[%s, %s, %s, %s]', :'kencom', :'odeon', :'depot', :'kahawa')::jsonb, '{}', :'night')),
          '(3,t,4)', 'a new place publishes version 3');
select is((select string_agg(z ->> 'name', ' ' order by z ->> 'name') from fleet.zone_set_for_engine(:'a'), jsonb_array_elements(zones) z),
          'Depot Kahawa Kencom Stage Yard', 'with the owner''s name, without Odeon, and with the owner''s own zone');
select is((select row(version, zones)::text
           from fleet.zone_set_auto_publish(:'a', format('[%s, %s]', :'kencom', :'kahawa')::jsonb, '{cell:250:-4600:147800}', '[]')),
          '(4,3)', 'retiring the depot drops it from version 4');
select ok((select retired_at is not null from fleet.auto_zones where tenant_id = :'a' and auto_key = 'cell:250:-4600:147800'),
          'and marks its layer row retired, not deleted');

create function pg_temp.kept(p_tenant uuid) returns text language sql as $$
    select format('%s sets, %s zones, %s layer, %s retired, %s spots, %s audit, %s events',
                  (select count(*) from fleet.zone_sets s where s.tenant_id = p_tenant),
                  (select count(*) from fleet.zones z where z.tenant_id = p_tenant),
                  (select count(*) from fleet.auto_zones a where a.tenant_id = p_tenant),
                  (select count(*) from fleet.auto_zones a where a.tenant_id = p_tenant and a.retired_at is not null),
                  (select count(*) from fleet.auto_night_spots n where n.tenant_id = p_tenant),
                  (select count(*) from audit.log l where l.tenant = p_tenant),
                  (select count(*) from core.events e where e.aggregate = 'tenant:' || p_tenant::text))
$$;
create function pg_temp.shown(p_zones jsonb) returns text language sql as $$
    select string_agg(format('%s/%s/%s', z ->> 'name', z ->> 'kind', z ->> 'main'), ' ' order by z ->> 'name')
    from jsonb_array_elements(p_zones) z
$$;
select pg_temp.kept(:'a') as kept_before \gset
select format('[%s, %s, %s]', :'kencom', :'depot', :'kahawa') as again \gset
select version as new_version, changed as new_changed, pg_temp.shown(zones) as new_shown
from fleet.zone_set_auto_preview(:'a', :'again', '{}', :'night') \gset

select is(:'new_version'::integer, 5, 'a preview reads the version the publish would carry');
select ok(:'new_changed'::boolean, 'and says the publish would change the set');
select is(pg_temp.kept(:'a'), :'kept_before', 'and keeps no set, zone, layer row, night spot, audit row or event');
select is((select version from fleet.zone_set_for_engine(:'a')), 4, 'so the engine still reads the published set');
select lives_ok(format('select * from fleet.zone_set_auto_publish(%L, %L, ''{}'', %L)', :'a', :'again', :'night'),
                'the same zones are then published');
select is(pg_temp.shown((select zones from fleet.zone_set_for_engine(:'a'))), :'new_shown',
          'and the engine reads exactly what the preview showed, the owner''s zones and names included');
select is((select row(version, changed)::text from fleet.zone_set_auto_preview(:'a', :'again', '{}', :'night')),
          '(5,f)', 'a preview of what is already published says it would change nothing');
select tap.throws_hint(format($$select * from fleet.zone_set_auto_preview(%L, '[]', '{}', '[]')$$, :'b'),
                       'RD409', 'zone_set_empty', 'and a set the publish would refuse is refused');

\set kahawa_near '{"key": "cell:250:-4700:147700", "name": "Kahawa", "lat": -1.17503, "lon": 36.9250, "radius_m": 150, "main": false}'
\set kahawa_moved '{"key": "cell:250:-4700:147700", "name": "Kahawa", "lat": -1.17572, "lon": 36.9250, "radius_m": 150, "main": false}'
select is((select row(version, published)::text
           from fleet.zone_set_auto_publish(:'a', format('[%s, %s, %s]', :'kencom', :'depot', :'kahawa_near')::jsonb, '{}', :'night')),
          '(5,f)', 'a place learned again 3 m off keeps its centre, so nothing is published');
select is((select lat from fleet.auto_zones where tenant_id = :'a' and auto_key = 'cell:250:-4700:147700'),
          -1.1750::double precision, 'and its layer row keeps the centre it had');
select is((select row(version, published)::text
           from fleet.zone_set_auto_publish(:'a', format('[%s, %s, %s]', :'kencom', :'depot', :'kahawa_moved')::jsonb, '{}', :'night')),
          '(6,t)', 'a place learned again 80 m off is published again');
select is((select lat from fleet.auto_zones where tenant_id = :'a' and auto_key = 'cell:250:-4700:147700'),
          -1.17572::double precision, 'at its new centre');

select is((select imei from fleet.auto_zone_sources(:'a')), null, 'a vehicle with no tracker linked is no source');
select is((fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1')).imei, :'d1', 'a tracker is linked');
select is((select imei || ' ' || (until is null) from fleet.auto_zone_sources(:'a')), :'d1' || ' true',
          'and its open link is a source');

select tap.throws_hint(format('select alerts.auto_zones_hold_set(%L, 3)', :'support'),
                       'RD403', 'permission_denied', 'support cannot change the SMS hold');
select tap.throws_hint(format('select alerts.auto_zones_hold_set(%L, 31)', :'ops'),
                       'RD400', 'hold_invalid', 'a hold over 30 days is refused');
select lives_ok(format('select alerts.auto_zones_hold_set(%L, 5)', :'ops'), 'ops sets a five-day hold');
select is((select auto_zones_hold_days from alerts.settings), 5, 'which is stored');
select is((select meta ->> 'old' || '>' || (meta ->> 'new') from audit.log where what = 'alerts.auto_zones_hold_set'),
          '3>5', 'and audited with the old and new values');

select * from finish();
