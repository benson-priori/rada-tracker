-- tenancy invites, support grants and ownership transfers: the paths that let someone new into a tenant or move
-- it to another owner, including the two-sided transfer and what a support grant may read.
select plan(27);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as heir \gset
select tap.mk_user('owner_user') as outsider \gset
select tap.mk_user('technician') as tech \gset
select tap.phone_of(:'heir') as heir_phone \gset
select tap.phone_of(:'tech') as tech_phone \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Tap Sacco', :'owner')).id as t \gset

select tap.throws_hint(format('select tenancy.invite_create(%L, %L, %L, %L, null, %L)',
                              :'outsider', :'t', '+254700222333', 'viewer', tap.hash('inv-1')),
                       'RD403', 'not_a_member', 'an outsider cannot invite');
select tap.throws_hint(format('select tenancy.invite_create(%L, %L, %L, %L, null, %L)',
                              :'owner', :'t', '+254700222333', 'owner', tap.hash('inv-1')),
                       'RD400', 'role_invalid', 'nobody is invited as owner');
select tap.throws_hint(format('select tenancy.invite_create(%L, %L, %L, %L, %L, %L)',
                              :'owner', :'t', '+254700222333', 'manager', '{}', tap.hash('inv-1')),
                       'RD400', 'vehicle_scope_empty', 'an invite with an empty scope is refused, never read as every vehicle');
select tap.throws_hint(format('select tenancy.invite_create(%L, %L, %L, %L, null, %L)',
                              :'owner', :'t', :'tech_phone', 'viewer', tap.hash('inv-1')),
                       'RD409', 'phone_in_use', 'a technician phone cannot be invited as a customer');
select tap.throws_hint(format('select tenancy.invite_create(%L, %L, %L, %L, null, %L)',
                              :'owner', :'t', tap.phone_of(:'owner'), 'viewer', tap.hash('inv-1')),
                       'RD409', 'already_member', 'an existing member is not invited again');

select (tenancy.invite_create(:'owner', :'t', :'heir_phone', 'manager', null, tap.hash('inv-1'))).id as inv \gset
select is((select count(*) from tenancy.invites_list(:'owner', :'t')), 1::bigint, 'the invite is listed');
select is((select count(*) from identity.users where phone = '+254700222444'), 0::bigint, 'no user is created for an unused number');
select (tenancy.invite_create(:'owner', :'t', '+254700222444', 'viewer', null, tap.hash('inv-2'))).id as inv2 \gset
select is((select count(*) from identity.users where phone = '+254700222444'), 1::bigint,
          'inviting an unknown number creates the customer so OTP can reach it');

select tap.throws_hint(format('select tenancy.invite_accept(%L, %L)', :'outsider', tap.hash('inv-1')),
                       'RD403', 'invite_phone_mismatch', 'an invite is bound to its phone');
select tap.throws_hint(format('select tenancy.invite_accept(%L, %L)', :'heir', tap.hash('nope')),
                       'RD404', 'invite_not_found', 'an unknown token is not found');
select is((select role from tenancy.invite_accept(:'heir', tap.hash('inv-1'))), 'manager', 'the invited role is granted');
select tap.throws_hint(format('select tenancy.invite_accept(%L, %L)', :'heir', tap.hash('inv-1')),
                       'RD404', 'invite_not_found', 'an invite is single use');
select ok(tenancy.invite_revoke(:'owner', :'t', :'inv2'), 'an open invite can be withdrawn');
select ok(not tenancy.invite_revoke(:'owner', :'t', :'inv2'), 'withdrawing twice is false');

select tap.throws_hint(format('select * from tenancy.support_grant_create(%L, %L, now() + interval ''48 hours'')', :'owner', :'t'),
                       'RD400', 'until_invalid', 'a grant lasts at most 24 hours');
select tap.throws_hint(format('select * from tenancy.support_grant_create(%L, %L, now() + interval ''1 hour'')', :'heir', :'t'),
                       'RD403', 'permission_denied', 'only the owner grants support access');
select (select grant_id from tenancy.support_grant_create(:'owner', :'t', now() + interval '1 hour')) as g \gset
select is((select grant_id from tenancy.support_grant_create(:'owner', :'t', now() + interval '2 hours')), :'g'::uuid,
          'a second call extends the same grant');
select is((select grant_id from tenancy.support_grant_active(:'support', :'t')), :'g'::uuid, 'support sees the active grant');
select tenancy.support_view_record(:'g', :'support', 'GET /fleet');
select is((select count(*) from audit.log l where l.tenant = :'t' and l.what = 'tenancy.support_view'), 1::bigint,
          'every read under a grant is in the owner activity list');
select ok(tenancy.support_grant_end(:'owner', :'t'), 'the owner can end it at once');
select is((select count(*) from tenancy.support_grant_active(:'support', :'t')), 0::bigint, 'and support loses access');

select tap.throws_hint(format('select * from tenancy.ownership_transfer_start(%L, %L, %L)', :'heir', :'t', :'outsider'),
                       'RD403', 'permission_denied', 'a manager cannot start a transfer');
select tap.throws_hint(format('select * from tenancy.ownership_transfer_start(%L, %L, %L)', :'owner', :'t', :'owner'),
                       'RD400', 'self_transfer', 'a transfer needs another user');
select (tenancy.ownership_transfer_start(:'owner', :'t', :'heir')).id as x \gset
select tap.throws_hint(format('select * from tenancy.ownership_transfer_accept(%L, %L)', :'outsider', :'x'),
                       'RD404', 'transfer_not_found', 'only the target accepts');
select is((select status from tenancy.ownership_transfer_accept(:'heir', :'x')), 'accepted', 'the target accepts first');
select is((select status from tenancy.ownership_transfer_confirm(:'ops', :'x')), 'completed',
          'the staff confirmation completes it');
select is((select string_agg(role, ' ' order by role) from tenancy.members_list(:'heir', :'t')),
          'manager owner', 'the old owner becomes a manager and the heir owns the tenant');

select * from finish();
