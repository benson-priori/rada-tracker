-- fleet named stages: staff create, edit, retire and restore a stage with its history; the text and place rules;
-- the office list; a fleet suggests a name for a published zone, sees only its own, withdraws it; staff approve it as
-- a new stage or onto one, or reject it; the candidates near a zone; the settings; the worker's read.
select plan(74);

select tap.mk_tenant('Stages A') as a \gset
select tap.mk_tenant('Stages B') as b \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as viewer \gset
select tap.mk_user('owner_user') as scoped \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'ops') as ops2 \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_member(:'a', :'owner', 'owner');
select tap.mk_member(:'a', :'viewer', 'viewer');
select tap.mk_member(:'a', :'scoped', 'manager', array['KDA 001A']);
select tap.mk_member(:'b', :'owner_b', 'owner');

insert into fleet.stage_catalogues(key, title, licence) values ('nbo-test', 'Test catalogue', 'CC0-1.0');
insert into fleet.stage_stops(catalogue, stop_id, name, lat, lon, radius_m)
values ('nbo-test', 'S1', 'Kencom', -1.28470, 36.82450, 40),
       ('nbo-test', 'S2', 'Archives/Moi Avenue', -1.28330, 36.82610, 40),
       ('nbo-test', 'FAR', 'Kitengela', -1.47000, 36.96000, 40);

select fleet.zone_upsert(:'owner', :'a', null, 'Moi Avenue', -1.28340, 36.82600, 150, true);
select fleet.zone_set_publish(:'owner', :'a');
select z.id as zone_a from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
where s.tenant_id = :'a' and s.status = 'published' \gset
select fleet.zone_set_create(:'owner', :'a');
select z.id as draft_zone from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
where s.tenant_id = :'a' and s.status = 'draft' \gset
select (fleet.zone_upsert(:'owner_b', :'b', null, 'Ngong Road', -1.29900, 36.78000, 150, true)).id as zb_draft \gset
select fleet.zone_set_publish(:'owner_b', :'b');
select z.id as zone_b from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
where s.tenant_id = :'b' and s.status = 'published' \gset

-- settings
select is((select row(candidates_within_m, radius_default_m)::text from fleet.stage_name_settings_get(:'ops')),
          '(400,100)', 'the settings start at the recommended seeds');
select tap.throws_hint($$select fleet.stage_name_settings_set('$$ || :'finance' || $$', 300, 80)$$,
                       'RD403', 'permission_denied', 'finance may not set the stage rules');
select tap.throws_hint($$select fleet.stage_name_settings_set('$$ || :'ops' || $$', 30, 80)$$,
                       'RD400', 'settings_invalid', 'a candidate distance under 50 m is refused');
select lives_ok($$select fleet.stage_name_settings_set('$$ || :'ops' || $$', 400, 100)$$,
                'the same values again change nothing');
select is((select count(*) from audit.log where what = 'fleet.stage_name_settings_set'), 0::bigint,
          'and are not audited');

-- create
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'finance' || $$', 'Archives', '{}', -1.2833, 36.8261,
                       null, 'customer', null, null, 'conductor on KDQ')$$,
                       'RD403', 'permission_denied', 'only staff with stage_catalogue enter stages');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'owner' || $$', 'Archives', '{}', -1.2833, 36.8261,
                       null, 'customer', null, null, 'conductor on KDQ')$$,
                       'RD403', 'not_staff', 'an owner may not enter a stage directly');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Call 0712345678', '{}', -1.2833,
                       36.8261, null, 'customer', null, null, 'x')$$,
                       'RD400', 'name_invalid', 'a name holding a phone number is refused');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', E'Arch\u202eives', '{}', -1.2833,
                       36.8261, null, 'customer', null, null, 'x')$$,
                       'RD400', 'name_invalid', 'a bidi override is refused');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Archives', '{}', -1.2833, 36.8261,
                       null, 'customer', null, null, '  ')$$,
                       'RD400', 'note_invalid', 'who said it is required');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Archives', '{}', -1.2833, 36.8261,
                       600, 'customer', null, null, 'x')$$,
                       'RD400', 'place_invalid', 'a radius over 500 m is refused');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Archives', '{}', 0, 0,
                       null, 'customer', null, null, 'x')$$,
                       'RD400', 'place_invalid', 'null island is not a place');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Archives', '{}', -1.2833, 36.8261,
                       null, 'owner', null, null, 'x')$$,
                       'RD400', 'source_invalid', 'source owner comes only from an approval');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Archives', '{}', -1.2833, 36.8261,
                       null, 'catalogue', 'nbo-test', 'NOPE', 'x')$$,
                       'RD400', 'stop_unknown', 'an unknown catalogue stop is refused');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Archives',
                       array['a','b','c','d','e','f','g','h','i','j','k'], -1.2833, 36.8261, null, 'customer', null,
                       null, 'x')$$,
                       'RD400', 'aliases_invalid', 'eleven other names are refused');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops' || $$', 'Archives', array['  '], -1.2833,
                       36.8261, null, 'customer', null, null, 'x')$$,
                       'RD400', 'aliases_invalid', 'a blank other name is refused, not dropped');

select * from fleet.named_stage_create(:'ops', '  Archives   Stage ', array['Archives', 'Archs', 'ARCHS', 'Moi Av'],
                                       -1.28330, 36.82610, null, 'customer', 'nbo-test', 'S2',
                                       'three conductors on the Thika Road route') \gset arch_
select is(:'arch_name'::text || '|' || :'arch_aliases'::text || '|' || :'arch_radius_m'::text || '|' || :'arch_version'::text,
          'Archives Stage|{Archives,Archs,"Moi Av"}|100|1',
          'spaces are made one, duplicate other names dropped, and the default radius taken');
select is((select row(change, reason, changed_by = :'ops')::text from fleet.named_stage_versions
           where stage_id = :'arch_id'),
          '(created,"three conductors on the Thika Road route",t)', 'version 1 is in the history with who said it');
select is((select count(*) from audit.log where what = 'fleet.named_stage_created' and meta ->> 'stage_id' = :'arch_id'),
          1::bigint, 'and audited');
select is((fleet.named_stage_create(:'ops', 'Archives Stage', array['Archives', 'Archs', 'Moi Av'], -1.28330,
                                    36.82610, 100, 'customer', 'nbo-test', 'S2', 'retry')).id::text,
          :'arch_id', 'the same stage again by the same staff member is a retry');
select tap.throws_hint($$select fleet.named_stage_create('$$ || :'ops2' || $$', 'archives stage', '{}', -1.2834,
                       36.8262, 50, 'customer', null, null, 'x')$$,
                       'RD409', 'stage_exists', 'a second stage of the same name at the same place is refused');
select is((fleet.named_stage_create(:'ops2', 'Archives Stage', '{}', -1.2000, 36.9000, 50, 'customer', null, null,
                                    'another town')).name, 'Archives Stage',
          'the same name far away is a different stage');
select (fleet.named_stage_create(:'ops', 'Kencom', array['Ambassadeur'], -1.28470, 36.82450, 80, 'catalogue',
                                 'nbo-test', 'S1', 'catalogue name confirmed by drivers')).id as kencom \gset

-- update, retire, restore
select tap.throws_hint($$select fleet.named_stage_update('$$ || :'ops' || $$', '$$ || :'arch_id'
                       || $$', 0, 'Archives', '{}', -1.2833, 36.8261, 100, 'fix')$$,
                       'RD409', 'version_conflict', 'an edit against an older version never overwrites');
select is((fleet.named_stage_update(:'ops', :'arch_id', 0, 'Archives Stage', array['Archives', 'Archs', 'Moi Av'],
                                    -1.28330, 36.82610, 100, 'retry')).version, 1,
          'the same values again change nothing, whatever the version');
select is((select row(name, aliases, version)::text
           from fleet.named_stage_update(:'ops', :'arch_id', 1, 'Archives', array['Archives Stage', 'Archs'],
                                         -1.28330, 36.82610, 120, 'passengers say Archives')),
          '(Archives,"{""Archives Stage"",Archs}",2)', 'a real edit is version 2');
select is((select string_agg(change || ':' || version, ',' order by version) from fleet.named_stage_versions
           where stage_id = :'arch_id'), 'created:1,edited:2', 'the history holds both versions');
select tap.throws_hint($$select fleet.named_stage_update('$$ || :'ops' || $$', '$$ || :'kencom'
                       || $$', 1, 'Archives', '{}', -1.28332, 36.82612, 80, 'x')$$,
                       'RD409', 'stage_exists', 'renaming onto a same-named stage at the same place is refused');
select is((fleet.named_stage_set_status(:'ops', :'arch_id', 2, 'retired', 'moved')).status, 'retired',
          'staff retire a stage');
select tap.throws_hint($$select fleet.named_stage_update('$$ || :'ops' || $$', '$$ || :'arch_id'
                       || $$', 3, 'Archives X', '{}', -1.2833, 36.8261, 100, 'x')$$,
                       'RD409', 'stage_retired', 'a retired stage is restored before it changes');
select is((select count(*) from fleet.named_stages_active() s where s.id = :'arch_id'), 0::bigint,
          'a retired stage names nothing');
select is((fleet.named_stage_set_status(:'ops', :'arch_id', 3, 'active', 'back')).version, 4,
          'and a restore brings it back as a new version');
select tap.throws_hint($$select fleet.named_stage_set_status('$$ || :'ops' || $$', '$$ || :'arch_id'
                       || $$', 4, 'deleted', 'x')$$,
                       'RD400', 'status_invalid', 'a stage is never deleted');
select tap.throws_hint($$select fleet.named_stage_get('$$ || :'ops' || $$', gen_random_uuid())$$,
                       'RD404', 'stage_not_found', 'an unknown stage is not found');

-- the office list
select is((select string_agg(name, ',' order by name) from fleet.named_stages_list(:'ops', '{"q": "archs"}')),
          'Archives', 'the search finds a stage by any part of another name');
select is((select string_agg(name, ',') from fleet.named_stages_list(:'ops',
           '{"near": {"lat": -1.2847, "lon": 36.8245}, "within_m": 500}')),
          'Kencom,Archives', 'near a point, nearest first, and only within the distance');
select is(fleet.named_stages_count(:'ops', '{"status": "active", "limit": 1}'), 3::bigint,
          'the count ignores the page');
select tap.throws_hint($$select fleet.named_stages_list('$$ || :'ops' || $$', '{"within_m": 100}')$$,
                       'RD400', 'filter_invalid', 'a distance with no point is refused');
select is((select string_agg(version::text, ',') from fleet.named_stage_history(:'ops', :'arch_id', 2)), '4,3',
          'the history is paged newest first');

-- suggest
select tap.throws_hint($$select fleet.stage_suggest('$$ || :'viewer' || $$', '$$ || :'a' || $$', '$$ || :'zone_a'
                       || $$', 'Konja', null)$$,
                       'RD403', 'permission_denied', 'a viewer may not suggest');
select tap.throws_hint($$select fleet.stage_suggest('$$ || :'scoped' || $$', '$$ || :'a' || $$', '$$ || :'zone_a'
                       || $$', 'Konja', null)$$,
                       'RD404', 'zone_not_found', 'a member with a vehicle scope gets no zone');
select tap.throws_hint($$select fleet.stage_suggest('$$ || :'owner' || $$', '$$ || :'a' || $$', '$$ || :'zone_b'
                       || $$', 'Konja', null)$$,
                       'RD404', 'zone_not_found', 'another fleet''s zone is not found');
select tap.throws_hint($$select fleet.stage_suggest('$$ || :'owner' || $$', '$$ || :'a' || $$', '$$ || :'draft_zone'
                       || $$', 'Konja', null)$$,
                       'RD404', 'zone_not_found', 'a draft zone is not a place the vehicles use');
select tap.throws_hint($$select fleet.stage_suggest('$$ || :'owner' || $$', '$$ || :'a' || $$', '$$ || :'zone_a'
                       || $$', '', null)$$,
                       'RD400', 'name_invalid', 'a name is required');
select * from fleet.stage_suggest(:'owner', :'a', :'zone_a', 'Konja', 'inbound from Thika Road') \gset sg_
select is(:'sg_status'::text || '|' || :'sg_zone_name'::text || '|' || :'sg_tenant_name'::text, 'open|Moi Avenue|Stages A',
          'the suggestion keeps the zone''s name');
select is((fleet.stage_suggest(:'owner', :'a', :'zone_a', 'konja', 'inbound from Thika Road')).id::text, :'sg_id',
          'the same name and note again is a retry');
select tap.throws_hint($$select fleet.stage_suggest('$$ || :'owner' || $$', '$$ || :'a' || $$', '$$ || :'zone_a'
                       || $$', 'Koja', null)$$,
                       'RD409', 'suggestion_open', 'one open suggestion per place');
select is((select count(*) from audit.log where what = 'fleet.stage_suggested' and tenant = :'a'), 1::bigint,
          'the suggestion is audited once, in the fleet''s activity');
select is(fleet.stage_suggestions_count(:'owner_b', :'b', '{}'), 0::bigint, 'another fleet sees none of it');
select is(fleet.stage_suggestions_count(:'scoped', :'a', '{}'), 0::bigint, 'nor does a scoped member');
select tap.throws_hint($$select fleet.stage_suggestion_withdraw('$$ || :'owner_b' || $$', '$$ || :'b' || $$', '$$
                       || :'sg_id' || $$')$$,
                       'RD404', 'suggestion_not_found', 'another fleet cannot withdraw it');
select is((select count(*) from fleet.named_stages_active() s where lower(s.name) = 'konja'), 0::bigint,
          'an open suggestion names nothing');

-- candidates
select is((select string_agg(kind || ':' || name, ',') from fleet.stage_candidates(:'owner', :'a', :'zone_a')),
          'stage:Archives,stage:Kencom,catalogue:Archives/Moi Avenue,catalogue:Kencom',
          'approved stages first, then catalogue stops, nearest first, within the distance');
select is((select covers from fleet.stage_candidates(:'owner', :'a', :'zone_a') where name = 'Archives'), true,
          'and the stage covering the zone says so');
select is((select count(*) from fleet.staff_stage_candidates(:'ops', -1.47, 36.96, null)), 1::bigint,
          'staff look around any point');

-- the office queue and decisions
select is((select string_agg(name || '@' || tenant_name, ',') from fleet.staff_stage_suggestions_list(:'ops', '{}')),
          'Konja@Stages A', 'the office queue shows open suggestions with their fleet');
select tap.throws_hint($$select fleet.staff_stage_suggestions_list('$$ || :'finance' || $$', '{}')$$,
                       'RD403', 'permission_denied', 'finance has no queue');
select tap.throws_hint($$select fleet.stage_suggestion_approve('$$ || :'ops' || $$', '$$ || :'sg_id' || $$', '$$
                       || :'arch_id' || $$', 1, 'Archives', array['Konja'], null, null)$$,
                       'RD409', 'version_conflict', 'approving onto a stage read at an older version is refused');
select is((select row(status, stage_name, decision_note)::text
           from fleet.stage_suggestion_approve(:'ops', :'sg_id', :'arch_id', 4, 'Archives', array['Archs', 'Konja'],
                                               null, 'kept Archives, added Konja')),
          '(approved,Archives,"kept Archives, added Konja")', 'staff approve onto an existing stage as another name');
select is((select row(version, aliases, radius_m)::text from fleet.named_stages where id = :'arch_id'),
          '(5,"{Archs,Konja}",120)', 'the stage takes the names at a new version and keeps its radius');
select is((select row(change, suggestion_id = :'sg_id', tenant_name)::text
           from fleet.named_stage_history(:'ops', :'arch_id', 1)),
          '(approved,t,"Stages A")', 'the history names the fleet whose name it was');
select is((fleet.stage_suggestion_approve(:'ops', :'sg_id', null, null, 'whatever', '{}', null, null)).stage_id::text,
          :'arch_id', 'approving again is a retry');
select tap.throws_hint($$select fleet.stage_suggestion_reject('$$ || :'ops' || $$', '$$ || :'sg_id' || $$', 'no')$$,
                       'RD409', 'suggestion_state', 'an approved suggestion cannot be rejected');
select tap.throws_hint($$select fleet.stage_suggestion_withdraw('$$ || :'owner' || $$', '$$ || :'a' || $$', '$$
                       || :'sg_id' || $$')$$,
                       'RD409', 'suggestion_state', 'nor withdrawn');
select is((select count(*) from audit.log where what = 'fleet.stage_suggestion_approved' and tenant = :'a'),
          1::bigint, 'the approval shows in the fleet''s activity');

select (fleet.stage_suggest(:'owner_b', :'b', :'zone_b', 'Prestige', 'Ngong Road, inbound')).id as sg_b \gset
select * from fleet.stage_suggestion_approve(:'ops', :'sg_b', null, null, 'Prestige', array['Prestige Plaza'], 60,
                                            null) \gset apb_
select is((select row(:'apb_status'::text, s.source, s.radius_m, s.lat)::text from fleet.named_stages s
           where s.id = :'apb_stage_id'),
          '(approved,owner,60,-1.299)', 'approved as a new stage of source owner at the zone''s centre');
select is((select count(*) from fleet.named_stages_active() s where s.name = 'Prestige'), 1::bigint,
          'and from then on it names every fleet''s zones there');

select (fleet.stage_suggest(:'owner_b', :'b', :'zone_b', 'Prestije', null)).id as sg_b2 \gset
select tap.throws_hint($$select fleet.stage_suggestion_reject('$$ || :'ops' || $$', '$$ || :'sg_b2' || $$', ' ')$$,
                       'RD400', 'note_invalid', 'a rejection says why');
select is((select row(status, decision_note)::text
           from fleet.stage_suggestion_reject(:'ops', :'sg_b2', 'a misspelling of Prestige, already approved')),
          '(rejected,"a misspelling of Prestige, already approved")', 'staff reject with a reason');
select is((select decision_note from fleet.stage_suggestions_list(:'owner_b', :'b', '{"status": "rejected"}')),
          'a misspelling of Prestige, already approved', 'the fleet sees why');

select (fleet.stage_suggest(:'owner_b', :'b', :'zone_b', 'Ngong Rd Stage', null)).id as sg_b3 \gset
select is((fleet.stage_suggestion_withdraw(:'owner_b', :'b', :'sg_b3')).status, 'withdrawn', 'the fleet withdraws');
select is((fleet.stage_suggestion_withdraw(:'owner_b', :'b', :'sg_b3')).status, 'withdrawn',
          'withdrawing again is a retry');
select is((select count(*) from audit.log where what = 'fleet.stage_suggestion_withdrawn' and tenant = :'b'),
          1::bigint, 'and is audited once');
select tap.throws_hint($$select fleet.stage_suggestion_approve('$$ || :'ops' || $$', '$$ || :'sg_b3' || $$', null,
                       null, 'Ngong Rd Stage', '{}', null, null)$$,
                       'RD409', 'suggestion_state', 'a withdrawn suggestion cannot be approved');
select is(fleet.staff_stage_suggestions_count(:'ops', '{}'), 0::bigint, 'the queue is empty');

select * from finish();
