-- tenancy.assert_member: the staff super path. A super acts inside any active tenant with every owner_user
-- permission and no support grant, whatever membership it happens to hold there, every other staff role still needs
-- a grant, the tenant context still scopes reads to that one tenant, and every audit row written under that power
-- carries by = super_admin.
select plan(22);

select tap.mk_tenant('S-X') as x \gset
select tap.mk_tenant('S-Y') as y \gset
select tap.mk_tenant('S-Z') as z \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'super') as super_viewer \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('owner_user') as owner_x \gset
select tap.mk_user('owner_user') as member_x \gset
select tap.mk_user('owner_user') as owner_y \gset
select tap.mk_user('owner_user') as outsider \gset
select tap.mk_member(:'x', :'owner_x', 'owner');
select tap.mk_member(:'x', :'member_x', 'member', array['KDA 777A']);
select tap.mk_member(:'x', :'super_viewer', 'viewer', array['KDA 777A']);
select tap.mk_member(:'y', :'owner_y', 'owner');

select is((select role from tenancy.assert_member(:'super', :'x', 'cash_record')), 'super_admin',
          'a super holds a write permission in a tenant it is no member of');
select is((select vehicle_scope from tenancy.assert_member(:'super', :'x', 'fleet_view')), null,
          'a super has no vehicle scope, so every vehicle is in reach');
select is(current_setting('app.actor_role', true), 'super_admin', 'the transaction is marked as super power');
select is(current_setting('app.tenant_id', true), :'x', 'context tenant is the tenant acted in');
select is(current_setting('app.bypass_rls', true), 'off', 'bypass stays off under super power');

select audit.record(:'super', :'x', 'fleet.vehicle_edited', '{"plate": "KDA 777A"}') as super_row \gset
select is((select meta ->> 'by' from audit.log where id = :'super_row'), 'super_admin',
          'an audit row written under super power says so');

select is((select role from tenancy.assert_member(:'super_viewer', :'x', 'cash_record')), 'super_admin',
          'a super who is also a viewer member of the tenant is not narrowed to viewer');
select is((select vehicle_scope from tenancy.assert_member(:'super_viewer', :'x', 'fleet_view')), null,
          'that membership''s vehicle scope does not narrow super power either');

select is((select role from tenancy.assert_member(:'super', :'y', 'payments_assign')), 'super_admin',
          'the same super acts in another tenant with no grant anywhere');

select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'ops', :'x', 'devices_view'),
                       'RD403', 'not_a_member', 'an ops staff still has no way in');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'finance', :'x', 'devices_view'),
                       'RD403', 'not_a_member', 'a finance staff still has no way in');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'support', :'x', 'devices_view'),
                       'RD403', 'not_a_member', 'a support staff without a grant still has no way in');
insert into tenancy.support_grants(tenant_id, granted_by, until) values (:'x', :'owner_x', now() + interval '1 hour');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'support', :'x', 'cash_record'),
                       'RD403', 'permission_denied', 'a support staff under a grant is still read-only');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'support', gen_random_uuid(), 'fleet_view'),
                       'RD403', 'not_a_member',
                       'the grant path refuses a tenant that does not exist, so no null status reaches the status check');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'outsider', :'x', 'fleet_view'),
                       'RD403', 'not_a_member', 'an owner_user who is no member is still refused');
update tenancy.tenants set status = 'closed' where id = :'z';
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'super', :'z', 'fleet_view'),
                       'RD403', 'tenant_inactive', 'a super is refused in a tenant that is not active');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'super', gen_random_uuid(), 'fleet_view'),
                       'RD403', 'not_a_member', 'a super is refused in a tenant that does not exist');
select tap.throws_hint(format('select tenancy.assert_member(%L, %L, %L)', :'super', :'x', 'staff_manage'),
                       'RD403', 'permission_denied', 'super power covers tenant permissions only');

select tenancy.assert_member(:'owner_x', :'x', 'cash_record');
select is(current_setting('app.actor_role', true), '', 'the mark is cleared when a member acts next');
select audit.record(:'owner_x', :'x', 'fleet.vehicle_edited', '{"plate": "KDA 777A"}') as owner_row \gset
select ok((select meta ->> 'by' from audit.log where id = :'owner_row') is null,
          'a member''s own audit row is not marked as super power');

select tenancy.assert_member(:'super', :'x', 'fleet_view');
set role rada_owner;
select is((select count(*) from tenancy.memberships), 3::bigint,
          'a super reads only the memberships of the tenant it acts in');
select is((select count(*) from tenancy.memberships m where m.tenant_id = :'y'), 0::bigint,
          'another tenant''s rows stay out of reach inside the same transaction');
reset role;

select * from finish();
