-- The read trail on staff reads of other users: identity.users_list writes users.listed and identity.user_get writes
-- users.viewed, once per answered call, after the read; a self read and a refused call write nothing.
select plan(16);

select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as other \gset

select count(*) as listed from identity.users_list(:'support', '{"kind": "owner_user", "q": "+2547"}') \gset
select is((select count(*) from audit.log where what = 'users.listed' and actor = :'support'), 1::bigint,
          'a staff listing writes one users.listed row');
select is((select meta from audit.log where what = 'users.listed' and actor = :'support'),
          jsonb_build_object('kind', 'owner_user', 'status', null, 'q', '+2547', 'limit', 100, 'offset', 0,
                             'rows', :listed),
          'naming its filters, the limit in force and the rows it returned');
select is((select tenant from audit.log where what = 'users.listed' and actor = :'support'), null::uuid,
          'as a platform row');

select identity.users_count(:'support', '{"kind": "owner_user", "q": "+2547"}') as counted \gset
select is((select count(*) from audit.log where what = 'users.counted' and actor = :'support'), 1::bigint,
          'a count leaves the same trace as the list: it answers the same question');
select is((select meta from audit.log where what = 'users.counted' and actor = :'support'),
          jsonb_build_object('kind', 'owner_user', 'status', null, 'q', '+2547', 'total', :counted),
          'naming its filters and the total it gave');
select is((select tenant from audit.log where what = 'users.counted' and actor = :'support'), null::uuid,
          'as a platform row');
select ok(:listed >= 2, 'the listing found the fixture owners');

select tap.throws_hint(format('select * from identity.users_list(%L, %L)', :'owner', '{}'),
                       'RD403', 'not_staff', 'an owner cannot list users');
select tap.throws_hint(format('select * from identity.users_list(%L, %L)', :'support', '{"limit": 501}'),
                       'RD400', 'filter_invalid', 'a limit over 500 is refused');
select is((select count(*) from audit.log where what = 'users.listed'), 1::bigint,
          'and neither refused listing leaves a row');

select is((select id from identity.user_get(:'support', :'other')), :'other'::uuid, 'staff read one owner');
select is((select meta from audit.log where what = 'users.viewed' and actor = :'support'),
          jsonb_build_object('user', :'other'::uuid), 'which writes one users.viewed row naming the user read');

select is((select id from identity.user_get(:'owner', :'owner')), :'owner'::uuid, 'an owner reads itself');
select tap.throws_hint(format('select * from identity.user_get(%L, %L)', :'owner', :'other'),
                       'RD403', 'permission_denied', 'an owner cannot read another user');
select tap.throws_hint(format('select * from identity.user_get(%L, %L)', :'support', gen_random_uuid()),
                       'RD404', 'user_unknown', 'an unknown user is refused');
select is((select count(*) from audit.log where what = 'users.viewed'), 1::bigint,
          'a self read, a refused read and an unknown user leave no row');

select * from finish();
