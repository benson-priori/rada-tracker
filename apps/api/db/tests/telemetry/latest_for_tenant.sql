-- telemetry.latest_for_tenant: membership, vehicle scope, devices without positions, cross-tenant denial, RLS.
select plan(9);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as scoped_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'scoped_a', 'member', array['KDA 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.luhn_imei('35400239563100') as da1 \gset
select tap.luhn_imei('35400239563200') as da2 \gset
select tap.luhn_imei('35400239563300') as db1 \gset
select tap.mk_device(:'da1', :'a', 'assigned', 'KDA 001A');
select tap.mk_device(:'da2', :'a', 'assigned', 'KDA 002A');
select tap.mk_device(:'db1', :'b', 'assigned', 'KDB 001B');
select telemetry.ingest_batch(:'da1', 'p', '', jsonb_build_array(tap.rec(now() - interval '1 minute', -1.3, 36.8, '{"239": 1}')));
select telemetry.ingest_batch(:'db1', 'p', '', jsonb_build_array(tap.rec(now() - interval '1 minute', -1.4, 36.9, '{"239": 0}')));

select is((select count(*) from telemetry.latest_for_tenant(:'owner_a', :'a')), 2::bigint, 'owner sees both devices');
select is((select count(*) from telemetry.latest_for_tenant(:'owner_a', :'a') where time is null), 1::bigint, 'a device without positions is listed with nulls');
select is((select (plate, ignition, lat) from telemetry.latest_for_tenant(:'owner_a', :'a') where imei = :'da1'), ('KDA 001A'::text, 1, -1.3::double precision), 'the latest position is joined');
select is((select string_agg(plate, ',') from telemetry.latest_for_tenant(:'scoped_a', :'a')), 'KDA 001A', 'a scoped member sees only plates in scope');
select tap.throws_hint(format('select * from telemetry.latest_for_tenant(%L, %L)', :'owner_b', :'a'), 'RD403', 'not_a_member', 'owner of B cannot read A');
select tap.throws_hint(format('select * from telemetry.latest_for_tenant(%L, %L)', :'owner_a', :'b'), 'RD403', 'not_a_member', 'owner of A cannot read B');

set role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from telemetry.latest), 1::bigint, 'RLS as rada_owner shows only latest rows of the tenant in context');
select set_config('app.bypass_rls', 'on', true);
select is((select count(*) from telemetry.latest), 2::bigint, 'bypass shows all');
reset role;
set role rada_api;
select is((select count(*) from telemetry.latest_for_tenant(:'owner_a', :'a')), 2::bigint, 'rada_api can call it');
reset role;

select * from finish();
