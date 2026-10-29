-- tenancy.member_holds: the second-permission check on a membership assert_member returned, with no raise. The
-- reports' money and export gates use it now, and app's property gates (0037) reuse it, so its answers are pinned.
select plan(13);

select tap.mk_tenant('Holds A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as scoped_a \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'scoped_a', 'member', array['KDA 001A']);
insert into tenancy.support_grants(tenant_id, granted_by, until) values (:'a', :'owner_a', now() + interval '1 hour');

select has_function('tenancy', 'member_holds', array['tenancy.membership_t', 'text'],
                    'member_holds(membership, permission) exists');
select isnt_definer('tenancy', 'member_holds', array['tenancy.membership_t', 'text'],
                    'member_holds reads under the calling procedure');
select is((select count(*)::integer from information_schema.role_routine_grants
           where routine_schema = 'tenancy' and routine_name = 'member_holds'
             and grantee in ('rada_api', 'rada_worker', 'rada_listener', 'PUBLIC')),
          0, 'no process role may call it');

select ok(tenancy.member_holds(tenancy.assert_member(:'owner_a', :'a', 'fleet_view'), 'payments_view'),
          'the owner holds payments_view');
select ok(tenancy.member_holds(tenancy.assert_member(:'scoped_a', :'a', 'fleet_view'), 'payments_view'),
          'a scoped member holds what its role holds; the scope narrows vehicles, not permissions');
select ok(not tenancy.member_holds(tenancy.assert_member(:'scoped_a', :'a', 'fleet_view'), 'cash_record'),
          'and not what its role lacks');
select ok(not tenancy.member_holds(tenancy.assert_member(:'owner_a', :'a', 'fleet_view'), 'no_such_permission'),
          'an unknown permission is false, never an error');
select ok(not tenancy.member_holds(null, 'fleet_view'), 'a null membership is false');

select is((tenancy.assert_member(:'support', :'a', 'fleet_view')).role, 'support_grant',
          'staff under a support grant get the support_grant role');
select ok(tenancy.member_holds(tenancy.assert_member(:'support', :'a', 'fleet_view'), 'payments_view'),
          'which reads the support_grant rows: payments_view is there');
select ok(not tenancy.member_holds(tenancy.assert_member(:'support', :'a', 'fleet_view'), 'export'),
          'and export is not, though every member role has it');
select ok(not tenancy.member_holds((:'a', 'support_grant', null)::tenancy.membership_t, 'team_manage'),
          'a support_grant membership never reads the owner rows');

delete from identity.permission_matrix where kind = 'owner_user' and role = 'member' and perm = 'payments_view';
select ok(not tenancy.member_holds(tenancy.assert_member(:'scoped_a', :'a', 'fleet_view'), 'payments_view'),
          'it follows the matrix: a role whose row is gone no longer holds it');
