-- identity.permission_matrix and list_role_permissions: the seeded matrix is the single source of permissions,
-- the role hierarchies hold, and the support-grant set is read-only.
select plan(16);

select is((select count(*) from identity.permission_matrix), 93::bigint, 'the matrix has 93 cells');
select is((select count(*) from identity.list_role_permissions()), 93::bigint, 'list_role_permissions returns them all');
select is((select count(distinct kind) from identity.list_role_permissions()), 4::bigint,
          'four kinds: owner_user, staff, technician, support_grant');

select is((select count(*) from identity.permission_matrix where kind = 'owner_user' and role = 'owner'), 18::bigint, 'owner holds 18');
select is((select count(*) from identity.permission_matrix where kind = 'owner_user' and role = 'manager'), 12::bigint, 'manager holds 12');
select is((select count(*) from identity.permission_matrix where kind = 'owner_user' and role = 'viewer'), 6::bigint, 'viewer holds 6');
select is((select count(*) from identity.permission_matrix where kind = 'staff' and role = 'super'), 19::bigint, 'super holds 19');
select is((select string_agg(role, ' ' order by role) from identity.permission_matrix where perm = 'platform_settings'),
          'ops super', 'platform_settings is staff''s, for super and ops only');
select is((select string_agg(kind || ':' || role, ' ' order by role) from identity.permission_matrix
           where perm = 'stage_catalogue'),
          'staff:ops staff:super', 'stage_catalogue is staff''s, for super and ops only');

select ok(not exists (select perm from identity.permission_matrix where kind = 'owner_user' and role = 'viewer'
                      except select perm from identity.permission_matrix where kind = 'owner_user' and role = 'manager'),
          'viewer is a subset of manager');
select ok(not exists (select perm from identity.permission_matrix where kind = 'owner_user' and role = 'manager'
                      except select perm from identity.permission_matrix where kind = 'owner_user' and role = 'owner'),
          'manager is a subset of owner');
select ok(not exists (select perm from identity.permission_matrix where kind = 'staff' and role in ('ops', 'finance', 'support')
                      except select perm from identity.permission_matrix where kind = 'staff' and role = 'super'),
          'every staff role is a subset of super');

select is((select string_agg(perm, ' ' order by perm) from identity.permission_matrix where kind = 'support_grant'),
          'devices_view fleet_view payments_view', 'a support grant is read-only');
select ok(not exists (select 1 from identity.permission_matrix
                      where kind = 'owner_user' and perm in ('staff_manage', 'audit_view_all', 'inventory_edit', 'inventory_view')),
          'no tenant role holds a staff permission');
select ok(exists (select 1 from identity.permission_matrix where kind = 'staff' and role = 'ops' and perm = 'customers_edit'),
          'ops may create customers and tenants');
select is((select count(*) from identity.permission_matrix where perm !~ '^[a-z_]{3,40}$'), 0::bigint,
          'every permission name is lower snake case');

select * from finish();
