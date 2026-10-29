-- audit.list_for_tenant verifies membership and permission inside, scopes rows by tenant, and RLS backs it up.
select plan(11);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('owner_user') as disabled_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'viewer_a', 'viewer');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_member(:'a', :'disabled_a', 'manager');
update identity.users set status = 'disabled' where id = :'disabled_a';
select set_config('app.bypass_rls', 'on', true);
select audit.record(:'owner_a', :'a', 'tap.a1', '{}');
select audit.record(:'owner_a', :'a', 'tap.a2', '{}');
select audit.record(:'owner_b', :'b', 'tap.b1', '{}');

select is((select count(*) from audit.list_for_tenant(:'owner_a', :'a', 10)), 2::bigint, 'owner sees only own tenant rows');
select is((select what from audit.list_for_tenant(:'owner_a', :'a', 1)), 'tap.a2', 'newest first and limit applied');
select tap.throws_hint(format('select * from audit.list_for_tenant(%L, %L, 10)', :'owner_b', :'a'), 'RD403', 'not_a_member', 'member of another tenant is refused');
select tap.throws_hint(format('select * from audit.list_for_tenant(%L, %L, 10)', :'viewer_a', :'a'), 'RD403', 'permission_denied', 'viewer lacks audit_view');
select tap.throws_hint(format('select * from audit.list_for_tenant(%L, %L, 10)', :'disabled_a', :'a'), 'RD403', 'actor_disabled', 'disabled user is refused');
select tap.throws_hint(format('select * from audit.list_for_tenant(%L, %L, 10)', gen_random_uuid(), :'a'), 'RD403', 'actor_unknown', 'unknown actor is refused');
select tap.throws_hint(format('select * from audit.list_for_tenant(%L, null, 10)', :'owner_a'), 'RD403', 'not_a_member', 'null tenant is refused');
update tenancy.tenants set status = 'suspended' where id = :'a';
select tap.throws_hint(format('select * from audit.list_for_tenant(%L, %L, 10)', :'owner_a', :'a'), 'RD403', 'tenant_inactive', 'suspended tenant is refused');
update tenancy.tenants set status = 'active' where id = :'a';

set role rada_api;
select is((select count(*) from audit.list_for_tenant(:'owner_a', :'a', 10)), 2::bigint, 'rada_api can call it');
reset role;
set role rada_listener;
select throws_ok(format('select * from audit.list_for_tenant(%L, %L, 10)', :'owner_a', :'a'), '42501', null, 'rada_listener cannot');
reset role;

set role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'b', true);
select is((select string_agg(what, ',') from audit.log where what like 'tap.%'), 'tap.b1', 'RLS as rada_owner shows only the tenant in context');
reset role;

select * from finish();
