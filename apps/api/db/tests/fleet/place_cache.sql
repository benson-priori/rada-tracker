-- fleet.place_cache_*: the geocoder's global place cache (adapters' PlaceStore) and staff's purge (F3): the round
-- trip, the key, expiry, every refusal of a put, the purge's gate and refusals, the dry run, a block that no put
-- replaces until it expires, the audit, the bounded prune, and the roles.
select plan(57);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('owner_user') as owner \gset
delete from fleet.place_cache;

-- The cache.
set role rada_worker;
select is((select count(*) from fleet.place_cache_get('nominatim', 2000, -644, 18408)), 0::bigint, 'a miss is no row');
select fleet.place_cache_put('nominatim', 2000, -644, 18408, -1.286389, 36.817223, 'Kencom Stage', 'stage',
                             'nominatim', 3600);
select is((select row(name, kind, source)::text from fleet.place_cache_get('nominatim', 2000, -644, 18408)),
          '("Kencom Stage",stage,nominatim)', 'a place round-trips unchanged');
select is((select count(*) from fleet.place_cache_get('fake', 2000, -644, 18408)), 0::bigint,
          'the provider is in the key, so a fake''s names never reach a real provider''s reads');
select is((select count(*) from fleet.place_cache_get('nominatim', 1000, -1288, 36816)), 0::bigint,
          'and so is the cell size');
select fleet.place_cache_put('nominatim', 2000, -644, 18408, -1.286389, 36.817223, 'Moi Avenue', 'road',
                             'nominatim', 3600);
select is((select name from fleet.place_cache_get('nominatim', 2000, -644, 18408)), 'Moi Avenue',
          'the last write wins');
reset role;
set role rada_api;
select fleet.place_cache_put('nominatim', 2000, 0, 18400, 0.0005, 36.8, '', 'unknown', 'nominatim', 3600);
select is((select row(name, kind)::text from fleet.place_cache_get('nominatim', 2000, 0, 18400)), '("",unknown)',
          'an empty answer is cached, and the API process shares the cache');
select is((select count(*) from fleet.place_cache_get('nominatim', 2000, -1, 18400)), 0::bigint,
          'the cell south of the equator is another cell');
reset role;
update fleet.place_cache set expires_at = now() - interval '1 second' where cell_lat = 0;
set role rada_api;
select is((select count(*) from fleet.place_cache_get('nominatim', 2000, 0, 18400)), 0::bigint,
          'an expired row is never served, pruned or not');

-- A put's refusals, one field wrong each.
select tap.throws_hint($$select fleet.place_cache_put('Nominatim', 2000, 1, 1, 0, 0, 'x', 'road', 'nominatim', 60)$$,
                       'RD400', 'place_invalid', 'a provider outside the grammar is refused');
select tap.throws_hint($$select fleet.place_cache_put('nominatim', 0, 1, 1, 0, 0, 'x', 'road', 'nominatim', 60)$$,
                       'RD400', 'place_invalid', 'a cell size of 0');
select tap.throws_hint($$select fleet.place_cache_put('nominatim', 2000, 1, 1, 'NaN', 0, 'x', 'road', 'nominatim', 60)$$,
                       'RD400', 'place_invalid', 'a point off the earth, NaN included');
select tap.throws_hint(format('select fleet.place_cache_put(%L, 2000, 1, 1, 0, 0, %L, %L, %L, 60)', 'nominatim',
                              repeat('a', 81), 'road', 'nominatim'),
                       'RD400', 'place_invalid', 'a name over 80 characters');
select tap.throws_hint(format('select fleet.place_cache_put(%L, 2000, 1, 1, 0, 0, %L, %L, %L, 60)', 'nominatim',
                              'Road' || chr(8238) || 'X', 'road', 'nominatim'),
                       'RD400', 'place_invalid', 'a bidi override in a name');
select tap.throws_hint(format('select fleet.place_cache_put(%L, 2000, 1, 1, 0, 0, %L, %L, %L, 60)', 'nominatim',
                              'Line' || chr(10) || 'Two', 'road', 'nominatim'),
                       'RD400', 'place_invalid', 'a line break in a name');
select tap.throws_hint($$select fleet.place_cache_put('nominatim', 2000, 1, 1, 0, 0, 'x', 'motorway', 'nominatim', 60)$$,
                       'RD400', 'place_invalid', 'an unknown kind');
select tap.throws_hint($$select fleet.place_cache_put('nominatim', 2000, 1, 1, 0, 0, 'x', 'road', 'nominatim', 0)$$,
                       'RD400', 'place_invalid', 'a ttl of 0');
select tap.throws_hint($$select fleet.place_cache_put('nominatim', 2000, 1, 1, 0, 0, 'x', 'road', 'nominatim', 31536001)$$,
                       'RD400', 'place_invalid', 'a ttl over a year');
select tap.throws_hint($$select fleet.place_cache_put('nominatim', 2000, 1, 1, 0, 0, null, 'road', 'nominatim', 60)$$,
                       'RD400', 'place_invalid', 'a null name; no name is the empty string');

-- The purge's gate and refusals.
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, 2000, -644, 18408, null, 30, true)', :'owner',
                              'nominatim'), 'RD403', 'not_staff', 'an owner cannot purge');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, 2000, -644, 18408, null, 30, true)', :'finance',
                              'nominatim'), 'RD403', 'permission_denied', 'nor finance staff, without platform_settings');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, null, null, null, null, 30, true)', :'ops',
                              'nominatim'), 'RD400', 'purge_invalid', 'a purge names a cell or a name');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, 2000, -644, 18408, %L, 30, true)', :'ops',
                              'nominatim', 'Moi'), 'RD400', 'purge_invalid', 'not both');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, 2000, null, null, %L, 30, true)', :'ops',
                              'nominatim', 'Moi'), 'RD400', 'purge_invalid', 'nor half a cell');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, null, null, null, %L, 30, true)', :'ops',
                              'nominatim', ' M '), 'RD400', 'purge_invalid',
                       'a name piece is at least 3 characters, so one keystroke cannot match everything');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, 2000, -644, 18408, null, 366, true)', :'ops',
                              'nominatim'), 'RD400', 'purge_invalid', 'a block is at most a year');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, 2000, -644, 18408, null, 30, null)', :'ops',
                              'nominatim'), 'RD400', 'purge_invalid', 'whether to apply is always stated');
select tap.throws_hint(format('select fleet.place_cache_purge(%L, null, 2000, -644, 18408, null, 30, true)', :'ops'),
                       'RD400', 'purge_invalid', 'and so is the provider');
reset role;

-- A lure in the cache, then the purge.
set role rada_worker;
select fleet.place_cache_put('nominatim', 2000, 10, 10, 0.02, 0.02, 'Mpesa Reversal Agent', 'poi', 'nominatim', 3600);
select fleet.place_cache_put('nominatim', 2000, 11, 11, 0.022, 0.022, 'MPESA REVERSAL', 'poi', 'nominatim', 3600);
select fleet.place_cache_put('nominatim', 2000, 12, 12, 0.024, 0.024, '100% Stage', 'stage', 'nominatim', 3600);
select fleet.place_cache_put('fake', 2000, 10, 10, 0.02, 0.02, 'Mpesa Reversal Agent', 'poi', 'fake', 3600);
reset role;
set role rada_api;
select is(fleet.place_cache_purge(:'ops', 'nominatim', null, null, null, 'mpesa reversal', 30, false), 2,
          'a dry run counts the cells a purge would change, whatever the case');
select is((select name from fleet.place_cache_get('nominatim', 2000, 10, 10)), 'Mpesa Reversal Agent',
          'and changes nothing');
select is(fleet.place_cache_purge(:'ops', 'nominatim', null, null, null, '%%%', 0, false), 0,
          'a name piece is plain text, so %%% matches nothing rather than everything');
reset role;
select is((select count(*) from audit.log where what = 'fleet.place_cache_purged' and actor = :'ops'), 0::bigint,
          'a dry run is not audited');
set role rada_api;
select is(fleet.place_cache_purge(:'ops', 'nominatim', null, null, null, 'mpesa reversal', 30, true), 2,
          'the purge blocks both cells');
select is((select row(name, kind)::text from fleet.place_cache_get('nominatim', 2000, 11, 11)), '("",unknown)',
          'a blocked cell reads as no name, so the provider is not asked again');
select is((select name from fleet.place_cache_get('fake', 2000, 10, 10)), 'Mpesa Reversal Agent',
          'another provider''s cache is untouched');
reset role;
set role rada_worker;
select fleet.place_cache_put('nominatim', 2000, 11, 11, 0.022, 0.022, 'MPESA REVERSAL', 'poi', 'nominatim', 3600);
select is((select name from fleet.place_cache_get('nominatim', 2000, 11, 11)), '',
          'a put does not replace a block, so a worker that asked just before the purge cannot put the name back');
reset role;
select is((select row(meta ->> 'provider', meta ->> 'name_contains', meta ->> 'block_days', meta ->> 'rows')::text
           from audit.log where what = 'fleet.place_cache_purged' and actor = :'ops'),
          '(nominatim,"mpesa reversal",30,2)', 'the purge is audited with its selector and count');
update fleet.place_cache set expires_at = now() - interval '1 second' where provider = 'nominatim' and cell_lat = 11;
set role rada_worker;
select fleet.place_cache_put('nominatim', 2000, 11, 11, 0.022, 0.022, 'Kenyatta Avenue', 'road', 'nominatim', 3600);
select is((select name from fleet.place_cache_get('nominatim', 2000, 11, 11)), 'Kenyatta Avenue',
          'once the block expires, a put caches a name again');
reset role;
select is((select blocked from fleet.place_cache where provider = 'nominatim' and cell_lat = 11), false,
          'and the row is no longer blocked');
set role rada_api;
select is(fleet.place_cache_purge(:'ops', 'nominatim', 2000, -644, 18408, null, 0, true), 1,
          'a purge by cell with no block deletes the row');
select is((select count(*) from fleet.place_cache_get('nominatim', 2000, -644, 18408)), 0::bigint,
          'so the next read is a miss, and the provider is asked again');
select is(fleet.place_cache_purge(:'ops', 'nominatim', 2000, -644, 18408, null, 0, true), 0,
          'a repeat finds nothing and changes nothing');
select is(fleet.place_cache_purge(:'ops', 'nominatim', 2000, -644, 18408, null, 30, false), 1,
          'a dry run of a block by cell counts its one cell, cached or not');
select is(fleet.place_cache_purge(:'ops', 'nominatim', 2000, -644, 18408, null, 30, true), 1,
          'a block by cell of a cell that is not cached inserts the blocked row');
select is((select row(name, kind)::text from fleet.place_cache_get('nominatim', 2000, -644, 18408)), '("",unknown)',
          'so the next read is the block, not a miss');
reset role;
select ok((select blocked and abs(lat - (-1.287)) < 1e-9 and abs(lon - 36.817) < 1e-9
           from fleet.place_cache where provider = 'nominatim' and cell_lat = -644),
          'its point is the cell''s centre');
set role rada_worker;
select fleet.place_cache_put('nominatim', 2000, -644, 18408, -1.289, 36.817, 'Mpesa Reversal Agent', 'poi', 'nominatim', 3600);
select is((select name from fleet.place_cache_get('nominatim', 2000, -644, 18408)), '',
          'and no put fills it while the block lasts');
reset role;
set role rada_api;
select tap.throws_hint(format('select fleet.place_cache_purge(%L, %L, 0, 1, 1, null, 30, true)', :'ops', 'nominatim'),
                       'RD400', 'purge_invalid', 'a cell outside the grid is refused, not a 500');
select is(fleet.place_cache_purge(:'ops', 'nominatim', 1000000, 90, 180, null, 30, true), 1,
          'a block on the last cell of the grid inserts too');
reset role;

-- The prune: the expired empty answer and the fake's row go, oldest first.
update fleet.place_cache set expires_at = now() - interval '1 hour' where provider = 'fake';
set role rada_worker;
select tap.throws_hint($$select fleet.job_prune_place_cache(0)$$, 'RD400', 'limit_invalid', 'the batch is 1..100000');
select is(fleet.job_prune_place_cache(1), 1, 'the prune deletes expired rows, at most the limit per call');
select is(fleet.job_prune_place_cache(10), 1, '... and the next call takes the rest');
select is(fleet.job_prune_place_cache(), 0, 'with nothing expired it deletes nothing');
reset role;
select is((select count(*) from fleet.place_cache), 5::bigint, 'rows not yet expired, the live blocks among them, are kept');

-- Roles.
set role rada_listener;
select throws_ok($$select * from fleet.place_cache_get('nominatim', 2000, 11, 11)$$, '42501', null,
                 'the listener cannot read the cache');
reset role;
set role rada_worker;
select throws_ok(format('select fleet.place_cache_purge(%L, %L, 2000, 11, 11, null, 0, true)', :'ops', 'nominatim'),
                 '42501', null, 'the worker cannot purge');
reset role;
select ok(not has_function_privilege('rada_api', 'fleet.job_prune_place_cache(integer)', 'execute'),
          'the prune is the worker''s alone');
select ok(not has_table_privilege('rada_api', 'fleet.place_cache', 'select')
          and not has_table_privilege('rada_worker', 'fleet.place_cache', 'insert'),
          'no process role touches the table directly');

select * from finish();
