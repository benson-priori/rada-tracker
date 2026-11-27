-- One person holding several kinds: sessions of either side, the office credential gates, the super cap through
-- every path, alert recipients and identity.user_role_grant.
select plan(24);

update identity.users u set status = 'disabled'
where exists (select 1 from identity.user_roles r where r.user_id = u.id and r.kind = 'staff' and r.role = 'super');
select tap.mk_user('staff', 'super') as super_a \gset
select tap.mk_user('staff', 'super') as super_b \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as person \gset
update identity.users set email = 'person-tap@rada.example' where id = :'person'::uuid;
select tap.mk_user('owner_user') as plain \gset

select tap.throws_hint(format('select identity.user_role_grant(%L, %L, ''staff'', ''ops'')', :'ops', :'person'), 'RD403', 'permission_denied',
                       'granting staff needs staff_manage');
select tap.throws_hint(format('select identity.user_role_grant(%L, %L, ''staff'', ''boss'')', :'super_a', :'person'), 'RD400', 'role_invalid',
                       'a staff role outside the set is refused');
select tap.throws_hint(format('select identity.user_role_grant(%L, %L, ''staff'', ''super'')', :'super_a', :'person'), 'RD409', 'super_admin_cap',
                       'a third super cannot be granted');
select lives_ok(format('select identity.user_role_grant(%L, %L, ''staff'', ''ops'')', :'super_a', :'person'), 'a staff role is granted to an owner user');
select tap.throws_hint(format('select identity.user_role_grant(%L, %L, ''staff'', ''ops'')', :'super_a', :'person'), 'RD409', 'role_held',
                       'granting a held kind again is refused');
select tap.throws_hint(format('select identity.user_role_grant(%L, %L, ''staff'', ''ops'')', :'super_a', :'plain'), 'RD400', 'email_invalid',
                       'staff needs an email');
select is((select array_agg(kind order by kind) from identity.user_roles where user_id = :'person'::uuid), array['owner_user', 'staff'],
          'the person holds both kinds, the legacy kind still owner_user');
select is((select kind from identity.users where id = :'person'::uuid), 'owner_user', 'the legacy kind is untouched');

select ok((select session_id from identity.session_create(:'person', 'staff', tap.hash('mr-at-1'), tap.hash('mr-rt-1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua')) is not null,
    'the person opens a staff session');
select ok((select session_id from identity.session_create(:'person', 'web', tap.hash('mr-at-2'), tap.hash('mr-rt-2'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua')) is not null,
    'and an app session');
select tap.throws_hint(format('select identity.session_create(%L, ''staff'', %L, %L, now() + interval ''15 minutes'', 1800, now() + interval ''12 hours'', null, false, ''1.2.3.4'', ''tap-ua'')',
                              :'plain', tap.hash('mr-at-3'), tap.hash('mr-rt-3')), 'RD400', 'kind_invalid', 'a user without the staff kind cannot open one');
select tap.throws_hint(format('select identity.session_create(%L, ''web'', %L, %L, now() + interval ''15 minutes'', 1800, now() + interval ''12 hours'', null, false, ''1.2.3.4'', ''tap-ua'')',
                              :'super_a', tap.hash('mr-at-4'), tap.hash('mr-rt-4')), 'RD400', 'kind_invalid', 'a staff-only user cannot open an app session');

update identity.users set password_hash = '$argon2id$v=19$m=65536,t=3,p=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA' where id = :'person'::uuid;
select is((select user_id from identity.staff_password_verify_begin('person-tap@rada.example', '1.2.3.4')), :'person'::uuid,
          'the office password step finds the person by email');
select lives_ok(format('select identity.staff_login_otp_create(%L::uuid, %L, %L, now() + interval ''2 minutes'')', :'person', tap.hash('mr-l'), tap.hash('123456')),
                'the staff login OTP is created for the person');
select is(identity.staff_password_only(:'person'::uuid), false, 'staff_password_only reads the staff kind');

select tap.throws_hint(format('select identity.staff_role_set(%L, %L, ''super'')', :'super_a', :'person'), 'RD409', 'super_admin_cap',
                       'staff_role_set cannot exceed the cap for a dual person');
update identity.users set status = 'disabled' where id = :'super_b'::uuid;
select lives_ok(format('select identity.staff_role_set(%L, %L, ''super'')', :'super_a', :'person'), 'with a free seat the person becomes super');
select is((select role from identity.user_roles where user_id = :'person'::uuid and kind = 'staff'), 'super', 'the staff row carries it');
select is((select kind || ':' || coalesce(staff_role, '-') from identity.users where id = :'person'::uuid), 'owner_user:-',
          'the legacy columns of a non-staff-primary person stay as they were');
select ok(exists (select 1 from identity.security_alert_recipients(null) r where r.user_id = :'person'::uuid),
          'a dual-role super receives security alerts');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, ''active'')', :'super_a', :'super_b'), 'RD409', 'super_admin_cap',
                       'reactivating a super beyond two is refused');
select tap.throws_hint(format('select identity.user_set_status(%L, %L, ''disabled'')', :'super_a', :'super_a'), 'RD409', 'self_disable',
                       'a super cannot disable itself');

select lives_ok(format('select identity.user_role_grant(%L, %L, ''technician'', ''in_house'')', :'super_a', :'plain'),
                'a technician kind is granted to an owner user');
select is(identity.holds_kind(:'plain'::uuid, array['technician']), true, 'holds_kind sees it');

select * from finish();
