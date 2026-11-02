-- fleet learned places: observe (idempotency, the trip and kind rules, every refusal, naming), the owner's list
-- (scope, filter, the page), rename, dismiss, promote through zone_upsert, and the bounded visit prune.
select plan(63);

select tap.mk_tenant('Places A') as a \gset
select tap.mk_premium(:'a');
select tap.mk_tenant('Places B') as b \gset
select tap.mk_premium(:'b');
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as viewer \gset
select tap.mk_user('owner_user') as scoped \gset
select tap.mk_user('owner_user') as outsider \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'viewer', 'viewer');
select tap.mk_member(:'a', :'scoped', 'manager', array['KDA 001A']);
select tap.mk_member(:'b', :'outsider', 'owner');
select (fleet.vehicle_create(:'owner', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'outsider', :'b', 'KDB 001B', null)).id as vb \gset

create temp table lp_trips(name text primary key, id uuid);
with made as (
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, operating_day, route_key)
    select :'a', :'v1', 'done', now() - make_interval(hours => 10 + v.i), now() - make_interval(hours => 9 + v.i),
           v.reason, current_date, v.n
    from (values (1, 't1', 'turned_back'), (2, 't2', 'turned_back'), (3, 't3', 'long_stop'), (4, 't5', 'long_stop'),
                 (5, 't6', 'turned_back'), (6, 't7', 'long_stop'), (7, 't8', 'turned_back'), (8, 't9', 'turned_back'),
                 (9, 'tarr', 'arrived')) v(i, n, reason)
    returning id, route_key)
insert into lp_trips select route_key, id from made;
select id as t1 from lp_trips where name = 't1' \gset
select id as t2 from lp_trips where name = 't2' \gset
select id as t3 from lp_trips where name = 't3' \gset
select id as t5 from lp_trips where name = 't5' \gset
select id as t6 from lp_trips where name = 't6' \gset
select id as t7 from lp_trips where name = 't7' \gset
select id as t8 from lp_trips where name = 't8' \gset
select id as t9 from lp_trips where name = 't9' \gset
select id as tarr from lp_trips where name = 'tarr' \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, operating_day)
values (:'a', :'v1', 'live', now() - interval '1 hour', current_date) returning id as tlive \gset
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, operating_day)
values (:'b', :'vb', 'done', now() - interval '3 hours', now() - interval '2 hours', 'turned_back', current_date)
returning id as tb \gset

-- observe
select place_id as pt, is_new as pt_new, visits as pt_visits
from fleet.learned_place_observe(:'a', :'v1', :'t1', 'turn', 2000, -618, 18438, -1.2345, 36.8765,
                                 now() - interval '1 hour', 'Githurai 45') \gset
select is(:'pt_new'::text || '/' || :'pt_visits'::text, 't/1', 'a first turn-back makes a candidate with one visit');
select is((select row(place_id = :'pt', is_new, visits)::text
           from fleet.learned_place_observe(:'a', :'v1', :'t1', 'turn', 2000, -618, 18438, -1.2345, 36.8765,
                                            now() - interval '1 hour', 'Githurai 45')),
          '(t,f,1)', 'replaying the trip returns its place and counts nothing');
select is((select row(place_id = :'pt', is_new, visits)::text
           from fleet.learned_place_observe(:'a', :'v1', :'t2', 'turn', 2000, -618, 18438, -1.2355, 36.8775,
                                            now() - interval '10 days', 'Other name')),
          '(t,f,2)', 'a second trip in the cell is a visit to the same place');
select is((select row(name, name_source, round(lat::numeric, 6), round(lon::numeric, 6), first_seen < now() - interval '9 days')::text
           from fleet.learned_places where id = :'pt'),
          '("Githurai 45",geocoder,-1.235000,36.877000,t)',
          'the geocoder name is kept, the point is the mean and first_seen moves back');
select is((select row(is_new, visits)::text
           from fleet.learned_place_observe(:'b', :'vb', :'tb', 'turn', 2000, -618, 18438, -1.2345, 36.8765, now(), null)),
          '(t,1)', 'the same cell in another tenant is another place');

select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'v1', :'t3', 'turn'), 'RD404', 'trip_not_found', 'a long stop is not counted as a turn');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'v1', :'tarr', 'turn'), 'RD404', 'trip_not_found', 'an arrival is not a place');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'v1', :'tlive', 'turn'), 'RD404', 'trip_not_found', 'a live trip is not counted');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'vb', :'t6', 'turn'), 'RD404', 'trip_not_found', 'a trip of another vehicle');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'vb', :'tb', 'turn'), 'RD404', 'trip_not_found', 'a trip of another tenant');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'v1', :'t6', 'loop'), 'RD400', 'kind_invalid', 'a kind other than turn or stop');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 0, -618, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'v1', :'t6', 'turn'), 'RD400', 'cell_invalid', 'a cell size of 0');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, 50000, 18438, -1.2345, 36.8765, now(), null)',
                              :'a', :'v1', :'t6', 'turn'), 'RD400', 'cell_invalid', 'cell indices of no point on earth');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2000, 36.8765, now(), null)',
                              :'a', :'v1', :'t6', 'turn'), 'RD400', 'point_invalid', 'a point outside its cell');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, %L::float8, 36.8765, now(), null)',
                              :'a', :'v1', :'t6', 'turn', 'NaN'), 'RD400', 'point_invalid', 'a NaN point');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now() + interval ''1 hour'', null)',
                              :'a', :'v1', :'t6', 'turn'), 'RD400', 'point_invalid', 'an end more than 5 minutes ahead');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), %L)',
                              :'a', :'v1', :'t6', 'turn', '0712345678 stage'), 'RD400', 'name_invalid', 'a name with a phone number');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), %L)',
                              :'a', :'v1', :'t6', 'turn', repeat('a', 81)), 'RD400', 'name_invalid', 'a name of 81 characters');
select tap.throws_hint(format('select * from fleet.learned_place_observe(%L, %L, %L, %L, 2000, -618, 18438, -1.2345, 36.8765, now(), %L)',
                              :'a', :'v1', :'t6', 'turn', 'Stage' || chr(10) || 'x'), 'RD400', 'name_invalid', 'a name with a line break');

select is((select row(is_new, visits)::text
           from fleet.learned_place_observe(:'a', :'v1', :'t3', 'stop', 2000, -500, 18400, -0.999, 36.801,
                                            now() + interval '4 minutes', null)),
          '(t,1)', 'a long stop makes an unnamed stop place, and the end may lead the clock by up to 5 minutes');
select id as ps from fleet.learned_places where tenant_id = :'a' and kind = 'stop' \gset
select fleet.learned_place_observe(:'a', :'v1', :'t5', 'stop', 2000, -500, 18400, -0.999, 36.801, now(), 'Kencom');
select is((select row(name, name_source, visits)::text from fleet.learned_places where id = :'ps'),
          '(Kencom,geocoder,2)', 'a geocoder name fills a place that has none');

-- rename
select is((select row(name, name_source)::text from fleet.learned_place_rename(:'owner', :'a', :'pt', '  Mwiki turn ')),
          '("Mwiki turn",owner)', 'the owner renames a place, trimmed, and the name is the owner''s');
select fleet.learned_place_rename(:'owner', :'a', :'pt', 'Mwiki turn');
select is((select count(*) from audit.log where what = 'fleet.learned_place_renamed' and meta ->> 'place_id' = :'pt'),
          1::bigint, 'renaming to the current name is not audited again');
select fleet.learned_place_observe(:'a', :'v1', :'t6', 'turn', 2000, -618, 18438, -1.2350, 36.8770, now(), 'X stage');
select is((select row(name, visits)::text from fleet.learned_places where id = :'pt'), '("Mwiki turn",3)',
          'the geocoder never replaces an owner''s name');
select tap.throws_hint(format('select fleet.learned_place_rename(%L, %L, %L, %L)', :'owner', :'a', :'pt', '   '),
                       'RD400', 'name_invalid', 'a blank rename');
select tap.throws_hint(format('select fleet.learned_place_rename(%L, %L, %L, %L)', :'viewer', :'a', :'pt', 'Y'),
                       'RD403', 'permission_denied', 'a viewer cannot rename');
select tap.throws_hint(format('select fleet.learned_place_rename(%L, %L, %L, %L)', :'scoped', :'a', :'pt', 'Y'),
                       'RD404', 'place_not_found', 'a scoped manager does not see a learned place');
select tap.throws_hint(format('select fleet.learned_place_rename(%L, %L, %L, %L)', :'outsider', :'b', :'pt', 'Y'),
                       'RD404', 'place_not_found', 'nor does another tenant, by the same answer');
select tap.throws_hint(format('select fleet.learned_place_dismiss(%L, %L, %L)', :'scoped', :'a', :'pt'),
                       'RD404', 'place_not_found', 'a scoped manager cannot dismiss it either');
select tap.throws_hint(format('select fleet.learned_place_dismiss(%L, %L, %L)', :'outsider', :'b', :'pt'),
                       'RD404', 'place_not_found', 'another tenant cannot dismiss it either');
select tap.throws_hint(format('select fleet.learned_place_promote(%L, %L, %L)', :'scoped', :'a', :'pt'),
                       'RD404', 'place_not_found', 'a scoped manager cannot promote it either');
select tap.throws_hint(format('select fleet.learned_place_promote(%L, %L, %L)', :'outsider', :'b', :'pt'),
                       'RD404', 'place_not_found', 'another tenant cannot promote it either');
select tap.throws_hint(format('select fleet.learned_place_rename(%L, %L, %L, %L)', :'outsider', :'a', :'pt', 'Y'),
                       'RD403', 'not_a_member', 'a non-member is refused before any lookup');

-- list
select is((select string_agg(name, ',') from fleet.learned_places_list(:'owner', :'a')), 'Mwiki turn',
          'the default list is the candidates with at least 3 visits');
select is((select string_agg(name, ',') from fleet.learned_places_list(:'owner', :'a', '{"min_visits": 1}')),
          'Mwiki turn,Kencom', 'ordered by visits, most first');
select is((select row(visits, visits_7d, inside_zone)::text from fleet.learned_places_list(:'viewer', :'a') where id = :'pt'),
          '(3,2,)', 'a viewer lists them; visits_7d leaves out the visit of 10 days ago; no zone covers it');
select is((select count(*) from fleet.learned_places_list(:'scoped', :'a', '{"min_visits": 1}')), 0::bigint,
          'a scoped member gets no rows');
select is((select count(*) from fleet.learned_places_list(:'outsider', :'b', '{"min_visits": 1}')), 1::bigint,
          'another tenant lists only its own place');
select tap.throws_hint(format('select * from fleet.learned_places_list(%L, %L, %L)', :'owner', :'a', '{"colour": 1}'),
                       'RD400', 'filter_invalid', 'an unknown filter key');
select tap.throws_hint(format('select * from fleet.learned_places_list(%L, %L, %L)', :'owner', :'a', '{"limit": 501}'),
                       'RD400', 'filter_invalid', 'a limit over 500');
select tap.throws_hint(format('select * from fleet.learned_places_list(%L, %L, %L)', :'owner', :'a', '{"status": "gone"}'),
                       'RD400', 'filter_invalid', 'an unknown status');
select tap.throws_hint(format('select * from fleet.learned_places_list(%L, %L, %L)', :'owner', :'a', '{"min_visits": "3"}'),
                       'RD400', 'filter_invalid', 'a number as a string');

-- dismiss
select is((select status from fleet.learned_place_dismiss(:'owner', :'a', :'ps')), 'dismissed', 'the owner dismisses a place');
select fleet.learned_place_dismiss(:'owner', :'a', :'ps');
select is((select count(*) from audit.log where what = 'fleet.learned_place_dismissed' and meta ->> 'place_id' = :'ps'),
          1::bigint, 'dismissing it again changes nothing and is not audited');
select is((select string_agg(name, ',') from fleet.learned_places_list(:'owner', :'a', '{"min_visits": 1}')), 'Mwiki turn',
          'a dismissed place is not listed by default');
select fleet.learned_place_observe(:'a', :'v1', :'t7', 'stop', 2000, -500, 18400, -0.999, 36.801, now(), null);
select is((select row(status, visits)::text from fleet.learned_places_list(:'owner', :'a', '{"status": "dismissed", "min_visits": 1}')),
          '(dismissed,3)', 'and keeps counting visits');

-- promote
select is((select row(name, radius_m, main)::text from fleet.learned_place_promote(:'owner', :'a', :'pt', 150)),
          '("Mwiki turn",150,f)', 'promoting adds a zone named after the place');
select zone_id as z1 from fleet.learned_places where id = :'pt' \gset
select is((select row(s.status, round(z.lat::numeric, 6))::text from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id where z.id = :'z1'),
          '(draft,-1.235000)', 'the zone is in the draft, at the mean point, not published');
select ok((select id = :'z1' from fleet.learned_place_promote(:'owner', :'a', :'pt')),
          'promoting a promoted place returns its zone');
select is((select count(*) from fleet.zones z where z.tenant_id = :'a'), 1::bigint, 'and adds none');
select tap.throws_hint(format('select fleet.learned_place_dismiss(%L, %L, %L)', :'owner', :'a', :'pt'),
                       'RD409', 'place_promoted', 'a place whose zone exists cannot be dismissed');
select fleet.zone_delete(:'owner', :'a', :'z1');
select is((select row(status, zone_id is null)::text from fleet.learned_places where id = :'pt'), '(promoted,t)',
          'deleting the zone from the draft clears it, and the place stays promoted');
select ok((select id <> :'z1' from fleet.learned_place_promote(:'owner', :'a', :'pt')),
          'such a place may be promoted again, to a new zone');
select zone_id as z2 from fleet.learned_places where id = :'pt' \gset
select fleet.zone_delete(:'owner', :'a', :'z2');
select is((select status from fleet.learned_place_dismiss(:'owner', :'a', :'pt')), 'dismissed', 'or dismissed');
select place_id as pu
from fleet.learned_place_observe(:'a', :'v1', :'t8', 'turn', 2000, -700, 18500, -1.399, 37.001, now(), null) \gset
select tap.throws_hint(format('select fleet.learned_place_promote(%L, %L, %L)', :'owner', :'a', :'pu'),
                       'RD400', 'name_invalid', 'an unnamed place is named before it is promoted');
select fleet.learned_place_rename(:'owner', :'a', :'pu', repeat('b', 70));
select tap.throws_hint(format('select fleet.learned_place_promote(%L, %L, %L)', :'owner', :'a', :'pu'),
                       'RD400', 'zone_invalid', 'a name too long for a zone is refused by the zone''s own rule');

-- prune
select fleet.learned_place_observe(:'a', :'v1', :'t9', 'turn', 2000, -618, 18438, -1.2350, 36.8770, now() - interval '40 days', null);
select tap.throws_hint('select fleet.job_prune_learned_visits(interval ''29 days'')', 'RD400', 'window_invalid',
                       'visits are kept at least 30 days');
select tap.throws_hint('select fleet.job_prune_learned_visits(interval ''30 days'', 0)', 'RD400', 'limit_invalid',
                       'a limit of 0');
update fleet.learned_place_visits set at = now() - interval '50 days' where trip_id = :'t8';
select is(fleet.job_prune_learned_visits(interval '30 days', 1), 1, 'one call deletes at most the limit of old visits');
select is((select string_agg(trip_id::text, ',') from fleet.learned_place_visits where trip_id in (:'t8', :'t9')),
          :'t9', 'the oldest goes first');
select is(fleet.job_prune_learned_visits(interval '30 days', 1), 1, 'the next call deletes the other visit older than the window');
select is(fleet.job_prune_learned_visits(interval '30 days', 1), 0, 'and the one after finds nothing');
select is((select row(visits, (select count(*) from fleet.learned_place_visits v where v.place_id = :'pt'))::text
           from fleet.learned_places where id = :'pt'),
          '(4,3)', 'the place keeps its lifetime visits');

select * from finish();
