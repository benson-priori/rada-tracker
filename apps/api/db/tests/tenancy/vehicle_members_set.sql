-- tenancy.vehicle_members_set: the vehicle-first counterpart of member_set_role. Who may call it, which vehicle it
-- accepts, who may be named, and what the rewrite does to each kind of scope: the named members gain the plate,
-- the other members with an explicit scope lose it, a member whose scope is null keeps every vehicle, and an empty
-- list scopes the vehicle to nobody. Scoped visibility is read back through fleet.visible_vehicle, so the test
-- asserts the access the owner actually bought, not only the array.
select plan(24);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as mgr \gset
select tap.mk_user('owner_user') as gains \gset
select tap.mk_user('owner_user') as keeps_two \gset
select tap.mk_user('owner_user') as sees_all \gset
select tap.mk_user('owner_user') as only_one \gset
select tap.mk_user('owner_user') as outsider \gset
select tap.mk_user('owner_user') as owner_b \gset

select (tenancy.tenant_create(:'ops', 'sacco', 'Scope Sacco', :'owner')).id as t \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Other Sacco', :'owner_b')).id as b \gset
select (fleet.vehicle_create(:'owner', :'t', 'KDV 001V', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner', :'t', 'KDV 002V', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDB 009B', null)).id as vb \gset

select set_config('app.bypass_rls', 'on', true);
select tap.mk_member(:'t', :'mgr', 'manager');
select tap.mk_member(:'t', :'gains', 'member', array['KDV 002V']);
select tap.mk_member(:'t', :'keeps_two', 'viewer', array['KDV 001V', 'KDV 002V']);
select tap.mk_member(:'t', :'sees_all', 'member');
select tap.mk_member(:'t', :'only_one', 'member', array['KDV 001V']);
select set_config('app.bypass_rls', '', true);

-- Only team_manage may say who a vehicle belongs to, and team_manage is the owner's alone.
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, %L)',
                              :'mgr', :'t', :'v1', array[:'gains']::text),
                       'RD403', 'permission_denied', 'a manager cannot rescope a vehicle');
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, %L)',
                              :'keeps_two', :'t', :'v1', array[:'gains']::text),
                       'RD403', 'permission_denied', 'nor a viewer');
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, %L)',
                              :'gains', :'t', :'v1', array[:'gains']::text),
                       'RD403', 'permission_denied', 'nor a plain member, not even for itself');
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, %L)',
                              :'outsider', :'t', :'v1', array[:'gains']::text),
                       'RD403', 'not_a_member', 'nor an outsider');
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, %L)',
                              :'owner', :'t', :'vb', array[:'gains']::text),
                       'RD404', 'vehicle_not_found', 'another fleet''s vehicle is not there to rescope');
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, %L)',
                              :'owner', :'t', gen_random_uuid(), array[:'gains']::text),
                       'RD404', 'vehicle_not_found', 'nor is a vehicle that does not exist');
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, %L)',
                              :'owner', :'t', :'v1', array[:'gains', :'outsider']::text),
                       'RD400', 'member_unknown', 'every id named is an active member of this fleet');
select tap.throws_hint(format('select tenancy.vehicle_members_set(%L, %L, %L, null)', :'owner', :'t', :'v1'),
                       'RD400', 'users_required', 'a missing list is refused, never read as "nobody"');
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'only_one'),
          array['KDV 001V'], 'and a refused call leaves every scope as it was');
select is((select plate from fleet.visible_vehicle(:'only_one', :'t', :'v1', 'fleet_view')), 'KDV 001V',
          'the member scoped to the plate can see the vehicle before the change');

-- The owner scopes KDV 001V to two members: one with an explicit scope and one who already sees everything.
select tenancy.vehicle_members_set(:'owner', :'t', :'v1', array[:'gains', :'sees_all']::uuid[]);
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'gains'),
          array['KDV 001V', 'KDV 002V'], 'a named member gains the plate, keeping the rest of its scope');
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'sees_all'),
          null, 'a member who sees every vehicle is left null, never turned into a list of one');
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'keeps_two'),
          array['KDV 002V'], 'a member not named loses this plate and keeps the others');
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'only_one'),
          '{}'::text[], 'a member left with no plate holds the empty scope, which is not "every vehicle"');
select tap.throws_hint(format('select * from fleet.visible_vehicle(%L, %L, %L, %L)',
                              :'only_one', :'t', :'v1', 'fleet_view'),
                       'RD404', 'vehicle_not_found', 'and that member can no longer see the vehicle at all');
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'mgr'),
          null, 'the manager''s open scope is untouched by a rewrite that never named it');
select is((select count(*) from audit.list_for_tenant(:'owner', :'t', 100) a
           where a.what = 'tenancy.vehicle_members_set'),
          1::bigint, 'one audit row for the whole rewrite');
select is((select a.meta -> 'plate' from audit.list_for_tenant(:'owner', :'t', 100) a
           where a.what = 'tenancy.vehicle_members_set' limit 1),
          '"KDV 001V"'::jsonb, 'the audit row names the plate');
select is((select a.meta -> 'was' from audit.list_for_tenant(:'owner', :'t', 100) a
           where a.what = 'tenancy.vehicle_members_set' limit 1),
          (select to_jsonb(array_agg(s.u order by s.u))
           from unnest(array[:'keeps_two', :'only_one']::uuid[]) as s(u)),
          'and who held it before, in id order');

-- Naming the same member twice is one member; the plate is already there, so nothing changes.
select tenancy.vehicle_members_set(:'owner', :'t', :'v1', array[:'gains', :'gains']::uuid[]);
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'gains'),
          array['KDV 001V', 'KDV 002V'], 'a repeated id is one member and the plate appears once');

-- An empty list is legitimate: no member is scoped to this vehicle.
select tenancy.vehicle_members_set(:'owner', :'t', :'v1', '{}'::uuid[]);
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'gains'),
          array['KDV 002V'], 'an empty list takes the plate off every explicit scope');
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'sees_all'),
          null, 'and still leaves the members who see every vehicle alone');
select is((select count(*) from audit.list_for_tenant(:'owner', :'t', 100) a
           where a.what = 'tenancy.vehicle_members_set'),
          3::bigint, 'each call is audited once, the no-op included');

select ok(has_function_privilege('rada_api', 'tenancy.vehicle_members_set(uuid,uuid,uuid,uuid[])', 'execute')
          and not has_function_privilege('rada_worker', 'tenancy.vehicle_members_set(uuid,uuid,uuid,uuid[])',
                                         'execute'),
          'the API may call it and the worker may not');

select * from finish();
