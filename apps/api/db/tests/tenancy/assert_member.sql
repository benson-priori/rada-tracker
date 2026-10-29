-- tenancy.assert_member: membership, tenant status, role permissions, vehicle scope, context, one owner, RLS,
-- and the support-grant path that lets staff read a tenant without a membership.
select plan(17);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as removed_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.mk_member(:'a', :'removed_a', 'manager');
update tenancy.memberships set status = 'removed' where user_id = :'removed_a';
select tap.mk_member(:'b', :'owner_b', 'owner');

select is((select role from tenancy.assert_member(:'owner_a', :'a', 'cash_record')), 'owner', 'owner holds cash_record');
select is((select vehicle_scope from tenancy.assert_member(:'member_a', :'a', 'fleet_view')), array['KDA 001A'], 'member scope is returned');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'member_a', :'a', 'cash_record'), 'RD403', 'permission_denied', 'member lacks cash_record');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'owner_b', :'a', 'fleet_view'), 'RD403', 'not_a_member', 'owner of B is not a member of A');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'removed_a', :'a', 'fleet_view'), 'RD403', 'not_a_member', 'removed membership does not count');
select tap.throws_hint(format('select tenancy.assert_member(%L, null, %L)', :'owner_a', 'fleet_view'), 'RD403', 'not_a_member', 'null tenant is refused');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', gen_random_uuid(), :'a', 'fleet_view'), 'RD403', 'actor_unknown', 'unknown actor is refused');
update tenancy.tenants set status = 'closed' where id = :'b';
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'owner_b', :'b', 'fleet_view'), 'RD403', 'tenant_inactive', 'closed tenant is refused');

select tenancy.assert_member(:'owner_a', :'a', 'team_manage');
select is(current_setting('app.tenant_id', true), :'a', 'context tenant is set');
select is(current_setting('app.bypass_rls', true), 'off', 'bypass is off in tenant context');

select throws_ok(format('insert into tenancy.memberships(tenant_id, user_id, role) values (%L, %L, %L)', :'a', :'owner_b', 'owner'), '23505', null, 'a tenant has exactly one active owner');

set role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from tenancy.memberships), 3::bigint, 'RLS as rada_owner shows only memberships of the tenant in context');
reset role;

select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'support', :'a', 'devices_view'), 'RD403', 'not_a_member', 'staff without an active grant is not a member');
insert into tenancy.support_grants(tenant_id, granted_by, until) values (:'a', :'owner_a', now() + interval '1 hour');
select is((select role from tenancy.assert_member(:'support', :'a', 'devices_view')), 'support_grant', 'staff with fleet_view_granted reads under an active grant');
select is((select vehicle_scope from tenancy.assert_member(:'support', :'a', 'fleet_view')), null, 'a support grant has no vehicle scope');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'support', :'a', 'cash_record'), 'RD403', 'permission_denied', 'a support grant is read-only');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'finance', :'a', 'devices_view'), 'RD403', 'not_a_member', 'staff without fleet_view_granted does not use the grant');

select * from finish();
