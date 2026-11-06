-- tenancy tenants and members: who may create a tenant, the single owner, listing, role and scope changes, and
-- removal (which signs out a user who has no other tenant).
select plan(32);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as manager \gset
select tap.mk_user('owner_user') as outsider \gset

select tap.throws_hint(format('select tenancy.tenant_create(%L, %L, %L, %L)', :'finance', 'sacco', 'Nope', :'owner'),
                       'RD403', 'permission_denied', 'finance cannot create a tenant');
select tap.throws_hint(format('select tenancy.tenant_create(%L, %L, %L, %L)', :'owner', 'sacco', 'Not mine', :'manager'),
                       'RD403', 'permission_denied', 'a customer creates a tenant only for itself');
select tap.throws_hint(format('select tenancy.tenant_create(%L, %L, %L, %L)', :'ops', 'cartel', 'Bad kind', :'owner'),
                       'RD400', 'kind_invalid', 'the kind is checked');
select tap.throws_hint(format('select tenancy.tenant_create(%L, %L, %L, %L)', :'ops', 'sacco', 'Ghost owner', gen_random_uuid()),
                       'RD404', 'user_unknown', 'the owner must exist');

select (tenancy.tenant_create(:'ops', 'sacco', 'Tap Sacco', :'owner')).id as t \gset
select is((select owner_user_id from tenancy.tenant_get(:'ops', :'t')), :'owner'::uuid, 'the tenant has its owner');
select is((select role from tenancy.members_list(:'owner', :'t') limit 1), 'owner', 'the owner is the first member');
select is((select count(*) from core.events where aggregate = 'tenant:' || :'t' and type = 'tenancy.tenant_created'),
          1::bigint, 'the other modules learn through the outbox');
select is((select name from tenancy.tenant_get(:'owner', :'t')), 'Tap Sacco', 'the owner can read its tenant');
select tap.throws_hint(format('select tenancy.tenant_get(%L, %L)', :'outsider', :'t'),
                       'RD403', 'not_a_member', 'an outsider cannot read it');
select ok((select count(*) from tenancy.tenants_list(:'ops', '{"q": "Tap"}')) >= 1::bigint, 'staff can list by name prefix');
select tap.mk_user('owner_user') as paged_owner \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Zz Paged One', :'paged_owner')).id as paged_1 \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Zz Paged Two', :'paged_owner')).id as paged_2 \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Zz Paged 100%', :'paged_owner')).id as paged_3 \gset
select is((select count(*) from tenancy.tenants_list(:'ops', '{"q": "pAGED"}')), 3::bigint,
          'q finds any part of the name, in any case');
select is(tenancy.tenants_count(:'ops', '{"q": "paged", "limit": 1, "offset": 2}'), 3::bigint,
          'the count takes the same filter and ignores its page');
select is((select count(*) from tenancy.tenants_list(:'ops', '{"q": "0%"}')), 1::bigint,
          'a percent sign in q is that character and no wildcard');
select is((select count(*) from tenancy.tenants_list(:'ops', '{"q": "Z_ P"}')), 0::bigint,
          'an underscore in q is that character and no wildcard');
select is((select array_agg(p.id) from (
               select id from tenancy.tenants_list(:'ops', '{"q": "paged", "limit": 1, "offset": 0}')
               union all select id from tenancy.tenants_list(:'ops', '{"q": "paged", "limit": 1, "offset": 1}')
               union all select id from tenancy.tenants_list(:'ops', '{"q": "paged", "limit": 1, "offset": 2}')
           ) p),
          (select array_agg(id) from tenancy.tenants_list(:'ops', '{"q": "paged"}')),
          'pages walk the list once each, in one order, though all three share a creation time');
select is((select count(*) from tenancy.tenants_list(:'ops', '{"q": "paged", "offset": 3}')), 0::bigint,
          'a page past the end is empty');
select tap.throws_hint(format('select tenancy.tenants_count(%L, %L)', :'ops', '{"offset": -1}'),
                       'RD400', 'filter_invalid', 'a negative offset is refused');
select tap.throws_hint(format('select * from tenancy.tenants_list(%L, %L)', :'ops', '{"offset": 1.5}'),
                       'RD400', 'filter_invalid', 'a part offset is refused');
select tap.throws_hint(format('select * from tenancy.tenants_list(%L, %L)', :'ops', '{"limit": 501}'),
                       'RD400', 'filter_invalid', 'a limit past 500 is refused');
select tap.throws_hint(format('select tenancy.tenants_count(%L, %L)', :'owner', '{}'),
                       'RD403', 'not_staff', 'the count is staff only, like the list');

select tap.mk_member(:'t', :'manager', 'viewer');
select tenancy.member_set_role(:'owner', :'t', :'manager', 'member', array['kda 001a', ' kda 001a ']);
select is((select vehicle_scope from tenancy.members_list(:'owner', :'t') m where m.user_id = :'manager'),
          array['KDA 001A'], 'plates are normalised and deduplicated');
select tap.throws_hint(format('select tenancy.member_set_role(%L, %L, %L, %L, %L)', :'owner', :'t', :'manager', 'manager', '{}'),
                       'RD400', 'vehicle_scope_empty', 'an empty scope is refused, never read as every vehicle');
select tap.throws_hint(format('select tenancy.member_set_role(%L, %L, %L, %L, %L)', :'owner', :'t', :'manager', 'manager', '{" ",""}'),
                       'RD400', 'vehicle_scope_empty', 'so is a scope of blanks');
select is((select row(role, vehicle_scope)::text from tenancy.members_list(:'owner', :'t') m where m.user_id = :'manager'),
          '(member,"{""KDA 001A""}")', 'and the refused change leaves the membership as it was');
select tap.throws_hint(format('select tenancy.member_set_role(%L, %L, %L, %L, null)', :'owner', :'t', :'owner', 'manager'),
                       'RD409', 'owner_immutable', 'the owner role is not editable');
select tap.throws_hint(format('select tenancy.member_set_role(%L, %L, %L, %L, null)', :'manager', :'t', :'manager', 'manager'),
                       'RD403', 'permission_denied', 'a member cannot promote itself');
select tap.throws_hint(format('select tenancy.member_set_role(%L, %L, %L, %L, null)', :'owner', :'t', :'outsider', 'viewer'),
                       'RD404', 'member_not_found', 'a non-member has no role to set');

select session_id as s1 from identity.session_create(:'manager', 'web', tap.hash('at-1'), tap.hash('rt-1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select ok(tenancy.member_remove(:'owner', :'t', :'manager'), 'the owner removes a member');
select is((select count(*) from identity.session_get_actor(tap.hash('at-1'))), 0::bigint,
          'a user with no tenant left is signed out');
select ok(not tenancy.member_remove(:'owner', :'t', :'manager'), 'removing twice is false');
select tap.throws_hint(format('select tenancy.member_remove(%L, %L, %L)', :'owner', :'t', :'owner'),
                       'RD409', 'owner_immutable', 'the owner cannot be removed');

select tenancy.tenant_set_status(:'ops', :'t', 'suspended');
select tap.throws_hint(format('select tenancy.members_list(%L, %L)', :'owner', :'t'),
                       'RD403', 'tenant_inactive', 'a suspended tenant refuses member reads');

select * from finish();
