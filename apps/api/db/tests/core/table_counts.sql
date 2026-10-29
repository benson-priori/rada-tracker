-- core.table_counts: exact counts per table, partitioned tables once, owner only.
select plan(6);

select tap.mk_tenant('A') as a \gset
select tap.luhn_imei('35400239563100') as d \gset
select tap.mk_device(:'d', :'a', 'assigned', 'KDA 001A');
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash)
select :'d', now() - (g * interval '1 second'), :'a', -1.3, 36.8, '{}', md5('{}')::uuid from generate_series(1, 25) g;

set role rada_owner;
select is((select rows from core.table_counts() where schema_name = 'telemetry' and relation = 'positions'), 25::bigint, 'a partitioned table is counted once, as the parent, exactly');
select is((select count(*) from core.table_counts() where relation like 'positions_%'), 0::bigint, 'partitions are not listed separately');
select is((select rows from core.table_counts() where schema_name = 'devices' and relation = 'devices'), 1::bigint, 'counts bypass tenant RLS');
select is((select rows from core.table_counts() where schema_name = 'core' and relation = 'schema_migrations'), (select count(*) from core.schema_migrations), 'migration table is included');
select is((select count(*) from core.table_counts() where schema_name = 'tap' or relation = 'pg_class'), 0::bigint, 'only application schemas are listed');
reset role;
set role rada_worker;
select throws_ok('select * from core.table_counts()', '42501', null, 'process roles cannot call it');
reset role;

select * from finish();
