-- fleet.zone_at: nearest centre wins; zones that share a centre give the point to the smaller radius, then to the
-- name in code-point order (the engine's rule); the longitude box holds far from the equator.
select plan(6);

select tap.mk_tenant('Zones') as t \gset
select set_config('app.bypass_rls', 'on', true);
insert into fleet.zone_sets(tenant_id, version, status, published_at) values (:'t', 1, 'published', now())
returning id as s \gset
insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m) values
    (:'t', :'s', 'Town', -1.2833, 36.8167, 600),
    (:'t', :'s', 'Stage', -1.2833, 36.8167, 80),
    (:'t', :'s', 'b', -1.3000, 36.8000, 100),
    (:'t', :'s', 'B', -1.3000, 36.8000, 100),
    (:'t', :'s', 'Museum', -1.2760, 36.8167, 600),
    (:'t', :'s', 'Far North', 65.0, 25.0, 1000);

select is(fleet.zone_at(:'t', -1.2833, 36.8172), 'Stage',
          'inside two zones that share a centre, the smaller one wins');
select is(fleet.zone_at(:'t', -1.2833, 36.8187), 'Town', 'outside the smaller one, the larger one holds the point');
select is(fleet.zone_at(:'t', -1.3000, 36.8003), 'B',
          'same centre and radius: the name decides, in code-point order (B before b)');
select is(fleet.zone_at(:'t', -1.2790, 36.8167), 'Museum', 'where two circles overlap, the nearer centre wins');
select is(fleet.zone_at(:'t', 65.0, 25.020), 'Far North',
          'at 65 degrees the longitude box keeps a point 938 m east of a 1000 m zone');
select is(fleet.zone_at(:'t', null, 36.8), null::text, 'no position, no zone');

select * from finish();
