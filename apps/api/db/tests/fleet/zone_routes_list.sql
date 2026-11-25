-- The owner app's route layer: fleet.zone_routes_list returns the learned routes of the current published set (or
-- of a set asked for) as the engine reads them, and nothing for a set of another tenant.
select plan(8);

select tap.mk_tenant('Layers A') as a \gset
select tap.mk_tenant('Layers B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');

select is((select count(*) from fleet.zone_routes_list(:'owner_a', :'a')), 0::bigint,
          'a fleet that never published zones has no routes');

select fleet.zone_upsert(:'owner_a', :'a', null, 'Town', -1.2864, 36.8237, 150, true);
select fleet.zone_upsert(:'owner_a', :'a', null, 'Westlands', -1.2676, 36.8108, 200, true);
select (fleet.zone_set_publish(:'owner_a', :'a')).id as set1 \gset
select z.id as town from fleet.zones z where z.zone_set_id = :'set1' and z.name = 'Town' \gset
select z.id as west from fleet.zones z where z.zone_set_id = :'set1' and z.name = 'Westlands' \gset

select is((select count(*) from fleet.zone_routes_list(:'owner_a', :'a')), 0::bigint,
          'nor does one whose learning has found nothing yet');

select fleet.zone_routes_auto_publish(:'a', 1, format(
    '[{"origin": "%1$s", "destination": "%2$s", "confidence": 0.8, "trips_seen": 40, "days_seen": 12, "vehicles_seen": 2,
       "checkpoints": [{"lat": -1.28, "lon": 36.82}, {"lat": -1.276, "lon": 36.816}, {"lat": -1.272, "lon": 36.813}]},
      {"origin": "%2$s", "destination": "%1$s", "confidence": 0.7, "trips_seen": 30, "days_seen": 10, "vehicles_seen": 2,
       "checkpoints": [{"lat": -1.272, "lon": 36.813}, {"lat": -1.28, "lon": 36.82}]}]', :'town', :'west')::jsonb);
select (fleet.zone_set_current(:'owner_a', :'a')).id as set2 \gset

select is((select array_agg(row(r.id, r.origin_zone, r.destination_zone, r.checkpoints)::text order by n)
           from fleet.zone_routes_list(:'owner_a', :'a') with ordinality r(id, origin_zone, destination_zone, checkpoints, n)),
          (select array_agg(row((e ->> 'id')::uuid, (e ->> 'origin')::uuid, (e ->> 'destination')::uuid,
                                e -> 'checkpoints')::text order by n)
           from jsonb_array_elements(fleet.zone_routes_json(:'set2')) with ordinality j(e, n)),
          'the current set''s routes, as the engine reads them and in its order');
select is((select r.checkpoints from fleet.zone_routes_list(:'owner_a', :'a') r
           join fleet.zones z on z.id = r.origin_zone where z.name = 'Westlands'),
          '[{"lat": -1.272, "lon": 36.813}, {"lat": -1.28, "lon": 36.82}]'::jsonb,
          'with the checkpoints in driving order');
select is((select bool_and(z.main and z.zone_set_id = :'set2')
           from fleet.zone_routes_list(:'owner_a', :'a') r
           join fleet.zones z on z.id in (r.origin_zone, r.destination_zone)),
          true, 'and both ends are route-end zones of that same set, so the zone layer draws them');
select is((select count(*) from fleet.zone_routes_list(:'owner_a', :'a', :'set1')), 0::bigint,
          'an older set asked for by id lists its own routes, here none');
select is((select count(*) from fleet.zone_routes_list(:'owner_b', :'b', :'set2')), 0::bigint,
          'another tenant''s set id lists nothing');
select tap.throws_hint(format('select * from fleet.zone_routes_list(%L, %L)', :'owner_b', :'a'),
                       'RD403', 'not_a_member', 'an actor who is not a member of the tenant is refused');

select * from finish();
