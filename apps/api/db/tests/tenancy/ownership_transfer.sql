-- Ownership transfer: the two-sided flow (start by phone, accept, staff confirm, complete in either order) and its
-- edges (expiry auto-cancel, phone resolution, one open per tenant, cancellation, a suspended tenant, and that only
-- rada_api holds the new procedures). The happy path of the older procedures is covered in invites_grants_transfers.
select plan(29);

select tap.mk_user('staff', 'ops') as ops \gset

-- Accept then confirm completes.
select tap.mk_user('owner_user') as owner1 \gset
select tap.mk_user('owner_user') as heir1 \gset
select tap.phone_of(:'heir1') as heir1_phone \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Transfer A', :'owner1')).id as ta \gset
select (tenancy.ownership_transfer_start_by_phone(:'owner1', :'ta', :'heir1_phone')).id as xa \gset
select is((select status from tenancy.ownership_transfer_accept(:'heir1', :'xa')), 'accepted', 'the target accepts first');
select is((select status from tenancy.ownership_transfer_confirm(:'ops', :'xa')), 'completed', 'the staff confirmation completes it');
select is((select string_agg(role, ' ' order by role) from tenancy.members_list(:'heir1', :'ta')),
          'manager owner', 'the old owner becomes a manager and the heir owns the tenant');
select ok((select vehicle_scope is null from tenancy.members_list(:'heir1', :'ta') where role = 'owner'),
          'the new owner has no vehicle scope');

-- Confirm then accept completes.
select tap.mk_user('owner_user') as owner2 \gset
select tap.mk_user('owner_user') as heir2 \gset
select tap.phone_of(:'heir2') as heir2_phone \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Transfer B', :'owner2')).id as tb \gset
select (tenancy.ownership_transfer_start_by_phone(:'owner2', :'tb', :'heir2_phone')).id as xb \gset
select is((select status from tenancy.ownership_transfer_confirm(:'ops', :'xb')), 'confirmed', 'staff confirm first');
select is((select status from tenancy.ownership_transfer_accept(:'heir2', :'xb')), 'completed', 'the target acceptance completes it');
select is((select count(*) from tenancy.members_list(:'heir2', :'tb') where role = 'owner'), 1::bigint,
          'completion leaves exactly one owner');

-- A manager cannot start; the owner cannot transfer to their own number.
select tap.mk_user('owner_user') as owner3 \gset
select tap.phone_of(:'owner3') as owner3_phone \gset
select tap.mk_user('owner_user') as mgr3 \gset
select tap.phone_of(:'mgr3') as mgr3_phone \gset
select tap.mk_user('owner_user') as heir3 \gset
select tap.phone_of(:'heir3') as heir3_phone \gset
select tap.mk_user('technician') as tech3 \gset
select tap.phone_of(:'tech3') as tech3_phone \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Transfer C', :'owner3')).id as tc \gset
select tenancy.invite_create(:'owner3', :'tc', :'mgr3_phone', 'manager', null, tap.hash('oc-mgr'));
select tenancy.invite_accept(:'mgr3', tap.hash('oc-mgr'));
select tap.throws_hint(format('select * from tenancy.ownership_transfer_start_by_phone(%L, %L, %L)', :'mgr3', :'tc', :'heir3_phone'),
                       'RD403', 'permission_denied', 'a manager cannot start a transfer');
select tap.throws_hint(format('select * from tenancy.ownership_transfer_start_by_phone(%L, %L, %L)', :'owner3', :'tc', :'owner3_phone'),
                       'RD400', 'self_transfer', 'the owner cannot transfer to their own number');
-- A technician number cannot receive a fleet.
select tap.throws_hint(format('select * from tenancy.ownership_transfer_start_by_phone(%L, %L, %L)', :'owner3', :'tc', :'tech3_phone'),
                       'RD409', 'phone_in_use', 'a technician number cannot receive a fleet');
-- An unknown number creates the incoming owner, who can accept with no prior membership.
select is((select count(*) from identity.users where phone = '+254700999001'), 0::bigint, 'the number is unknown before the start');
select (tenancy.ownership_transfer_start_by_phone(:'owner3', :'tc', '+254700999001')).id as xc \gset
select is((select count(*) from identity.users where phone = '+254700999001'), 1::bigint, 'an unknown number creates the incoming owner');
select (select id from identity.users where phone = '+254700999001') as newheir \gset
select is((select status from tenancy.ownership_transfer_accept(:'newheir', :'xc')), 'accepted',
          'the created owner accepts with no prior membership');
select is((select count(*) from tenancy.ownership_transfers_for_me(:'newheir')), 1::bigint,
          'the open transfer is addressed to the created owner, who is a member of no tenant');

-- A second start while one is open is refused; an expired transfer blocks accept and confirm and is auto-cancelled
-- by a new start.
select tap.mk_user('owner_user') as owner4 \gset
select tap.mk_user('owner_user') as heir4 \gset
select tap.phone_of(:'heir4') as heir4_phone \gset
select tap.mk_user('owner_user') as heir4b \gset
select tap.phone_of(:'heir4b') as heir4b_phone \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Transfer D', :'owner4')).id as td \gset
select (tenancy.ownership_transfer_start_by_phone(:'owner4', :'td', :'heir4_phone')).id as xd \gset
select tap.throws_hint(format('select * from tenancy.ownership_transfer_start_by_phone(%L, %L, %L)', :'owner4', :'td', :'heir4b_phone'),
                       'RD409', 'transfer_open', 'a second start while one is open is refused');
select set_config('app.bypass_rls', 'on', true);
update tenancy.ownership_transfers set expires_at = now() - interval '1 day' where id = :'xd';
select set_config('app.bypass_rls', 'off', true);
select tap.throws_hint(format('select * from tenancy.ownership_transfer_accept(%L, %L)', :'heir4', :'xd'),
                       'RD409', 'transfer_expired', 'an expired transfer cannot be accepted');
select tap.throws_hint(format('select * from tenancy.ownership_transfer_confirm(%L, %L)', :'ops', :'xd'),
                       'RD409', 'transfer_expired', 'an expired transfer cannot be confirmed');
select (tenancy.ownership_transfer_start_by_phone(:'owner4', :'td', :'heir4b_phone')).id as xd2 \gset
select is((select status from tenancy.ownership_transfers where id = :'xd'), 'cancelled',
          'a new start auto-cancels the expired transfer');
select is((select count(*) from audit.log where tenant = :'td' and what = 'tenancy.transfer_expired'), 1::bigint,
          'the auto-cancel is audited as tenancy.transfer_expired');
select ok(:'xd2' <> :'xd', 'the new start created a fresh transfer');

-- Cancel by a non-party, non-staff user is answered as not found; a cancel retry is false.
select tap.mk_user('owner_user') as owner5 \gset
select tap.mk_user('owner_user') as heir5 \gset
select tap.phone_of(:'heir5') as heir5_phone \gset
select tap.mk_user('owner_user') as outsider5 \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Transfer E', :'owner5')).id as te \gset
select (tenancy.ownership_transfer_start_by_phone(:'owner5', :'te', :'heir5_phone')).id as xe \gset
select tap.throws_hint(format('select tenancy.ownership_transfer_cancel(%L, %L)', :'outsider5', :'xe'),
                       'RD404', 'transfer_not_found', 'a non-party, non-staff user cannot see the transfer to cancel it');
select ok(tenancy.ownership_transfer_cancel(:'owner5', :'xe'), 'the owner cancels the open transfer');
select ok(not tenancy.ownership_transfer_cancel(:'owner5', :'xe'), 'cancelling it again is false');

-- A suspended tenant blocks accept and confirm.
select tap.mk_user('owner_user') as owner6 \gset
select tap.mk_user('owner_user') as heir6 \gset
select tap.phone_of(:'heir6') as heir6_phone \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Transfer F', :'owner6')).id as tf \gset
select (tenancy.ownership_transfer_start_by_phone(:'owner6', :'tf', :'heir6_phone')).id as xf \gset
update tenancy.tenants set status = 'suspended' where id = :'tf';
select tap.throws_hint(format('select * from tenancy.ownership_transfer_accept(%L, %L)', :'heir6', :'xf'),
                       'RD403', 'tenant_inactive', 'a suspended tenant blocks accept');
select tap.throws_hint(format('select * from tenancy.ownership_transfer_confirm(%L, %L)', :'ops', :'xf'),
                       'RD403', 'tenant_inactive', 'a suspended tenant blocks confirm');

-- Only rada_api holds the new procedures.
select ok(not has_function_privilege('rada_listener', 'tenancy.ownership_transfer_start_by_phone(uuid,uuid,text)', 'execute'),
          'rada_listener cannot start a transfer by phone');
select ok(not has_function_privilege('rada_worker', 'tenancy.ownership_transfer_start_by_phone(uuid,uuid,text)', 'execute'),
          'rada_worker cannot start a transfer by phone');
select ok(not has_function_privilege('rada_listener', 'tenancy.ownership_transfers_for_me(uuid)', 'execute'),
          'rada_listener cannot read the transfers addressed to a user');
select ok(not has_function_privilege('rada_worker', 'tenancy.ownership_transfers_for_me(uuid)', 'execute'),
          'rada_worker cannot read the transfers addressed to a user');

select * from finish();
