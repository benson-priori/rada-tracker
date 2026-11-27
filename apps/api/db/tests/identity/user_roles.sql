-- identity.user_roles: one person may hold several kinds; permissions union across them; the legacy users.kind and
-- staff_role no longer gate; email sign-in reaches a staff-kind user; roles are exposed by the user readers.
select plan(23);

select tap.mk_user('staff', 'ops') as dual \gset
select tap.mk_user('staff', 'super') as boss \gset
select tap.mk_user('owner_user') as plain_owner \gset
select tap.mk_tenant('dual fleet') as tenant \gset
select tap.mk_member(:'tenant'::uuid, :'dual'::uuid, 'manager');

select is((select count(*) from identity.user_roles where user_id = :'dual'::uuid), 1::bigint,
          'a user created with one kind gets one role row, by the sync trigger');
select is((select role from identity.user_roles where user_id = :'dual'::uuid and kind = 'staff'), 'ops', 'the row carries the staff role');

insert into identity.user_roles(user_id, kind, role) values (:'dual'::uuid, 'owner_user', null);
select is((select count(*) from identity.user_roles where user_id = :'dual'::uuid), 2::bigint, 'the same user can hold staff and owner_user');
select throws_ok(format('insert into identity.user_roles(user_id, kind, role) values (%L, ''staff'', ''owner'')', :'plain_owner'),
                 '23514', null, 'a staff role outside the staff set is refused');
select throws_ok(format('insert into identity.user_roles(user_id, kind, role) values (%L, ''owner_user'', ''ops'')', :'plain_owner'),
                 '23514', null, 'an owner_user row cannot carry a role');
select throws_ok(format('insert into identity.user_roles(user_id, kind, role) values (%L, ''staff'', ''ops'')', :'dual'),
                 '23505', null, 'one row per user and kind');

select ok(exists (select 1 from identity.user_permissions(:'dual'::uuid) p where p = 'customers_view'), 'staff permissions are held');
select ok(exists (select 1 from identity.user_permissions(:'dual'::uuid) p where p = 'cash_record'), 'owner permissions through the membership are held');
select ok(not exists (select 1 from identity.user_permissions(:'dual'::uuid) p where p = 'staff_manage'), 'a permission of a role not held is absent (ops is not super)');
select is((select count(*) from identity.user_permissions(:'dual'::uuid)),
          (select count(distinct perm) from identity.permission_matrix pm
           where (pm.kind = 'staff' and pm.role = 'ops') or (pm.kind = 'owner_user' and pm.role = 'manager')),
          'the permissions are the union of the staff ops and owner manager sets, without duplicates');
select is((select count(*) from identity.user_permissions(:'plain_owner'::uuid)), 0::bigint, 'an owner with no membership holds nothing');

update identity.users set kind = 'owner_user', staff_role = null where id = :'boss'::uuid;
select ok(exists (select 1 from identity.user_roles where user_id = :'boss'::uuid and kind = 'staff' and role = 'super'),
          'changing the legacy kind keeps the staff role row');
select ok(exists (select 1 from identity.user_roles where user_id = :'boss'::uuid and kind = 'owner_user'), 'and adds the new kind');

update identity.users set email = 'dual-tap@rada.example' where id = :'dual'::uuid;
select is((select user_id from identity.email_otp_issue('dual-tap@rada.example', '1.2.3.4', tap.hash('111111'), interval '5 minutes')),
          :'dual'::uuid, 'email_otp_issue sends a code to a staff-kind user');

select is((select roles from identity.user_get(:'dual'::uuid, :'dual'::uuid)), array['owner_user', 'staff']::text[],
          'user_get lists every kind held');
select is((select roles from identity.user_contact(:'dual'::uuid)), array['owner_user', 'staff']::text[], 'user_contact lists every kind held');

-- The staff gate reads user_roles, not the legacy columns.
select tap.mk_user('owner_user') as legacy_owner \gset
insert into identity.user_roles(user_id, kind, role) values (:'legacy_owner'::uuid, 'staff', 'ops');
select is(identity.staff_role_of(:'legacy_owner'::uuid), 'ops', 'staff_role_of reads the staff row of a legacy owner_user');
select is(identity.assert_staff(:'legacy_owner'::uuid, 'customers_view'), 'ops', 'assert_staff passes for a staff role held only in user_roles');
select tap.throws_hint(format('select identity.assert_staff(%L, ''staff_manage'')', :'legacy_owner'), 'RD403', 'permission_denied',
                       'and still refuses a permission that role lacks');
select ok(identity.staff_has(:'legacy_owner'::uuid, 'customers_view'), 'staff_has agrees');
select tap.throws_hint(format('select identity.assert_staff(%L, ''customers_view'')', :'plain_owner'), 'RD403', 'not_staff',
                       'a user without the staff kind is not staff');
update identity.users set status = 'disabled' where id = :'legacy_owner'::uuid;
select ok(not identity.staff_has(:'legacy_owner'::uuid, 'customers_view') and identity.staff_role_of(:'legacy_owner'::uuid) is null,
          'a disabled user holds no staff role');
update identity.users set status = 'active' where id = :'legacy_owner'::uuid;
select session_id as s_legacy from identity.session_create(:'legacy_owner', 'web', tap.hash('ur-at-1'), tap.hash('ur-rt-1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset
select is((select array[kind, staff_role] || roles from identity.session_get_actor(tap.hash('ur-at-1'))),
          array['owner_user', 'ops', 'owner_user', 'staff'], 'session_get_actor carries the staff role and every kind held');

select * from finish();
