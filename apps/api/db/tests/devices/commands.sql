-- Command queue: validation, tenant and staff paths, verb allowlist, one in flight, state machine, visibility, RLS.
select plan(41);

select tap.mk_tenant('A') as a \gset
select tap.mk_premium(:'a');
select tap.mk_tenant('B') as b \gset
select tap.mk_premium(:'b');
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'viewer_a', 'viewer');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.luhn_imei('35400239563100') as da \gset
select tap.luhn_imei('35400239563200') as db \gset
select tap.luhn_imei('35400239563300') as ds \gset
select tap.luhn_imei('35400239563400') as dr \gset
select tap.mk_device(:'da', :'a', 'assigned', 'KDA 001A');
select tap.mk_device(:'db', :'b', 'assigned', 'KDB 002B');
select tap.mk_device(:'ds');
select tap.mk_device(:'dr', null, 'retired');

select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', '   ', 'tap'), 'RD400', 'command_length', 'blank command is refused');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', repeat('x', 1001), 'tap'), 'RD400', 'command_length', 'over-long command is refused');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getgps' || chr(233), 'tap'), 'RD400', 'command_not_ascii', 'non-ASCII command is refused');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getgps', ''), 'RD400', 'source_invalid', 'empty source is refused');

select devices.enqueue_command(:'owner_a', :'a', :'da', ' getinfo ', 'tap') as c1 \gset
select is((select (command, tenant_id, actor, status) from devices.commands where id = :'c1'), ('getinfo'::text, :'a'::uuid, :'owner_a'::uuid, 'queued'::text), 'tenant member queues a read command, trimmed, with tenant and actor');
select is((select count(*) from audit.log where what = 'devices.command_enqueued' and (meta->>'command_id')::bigint = :'c1'), 1::bigint, 'enqueue is audited');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'db', 'getinfo', 'tap'), 'RD404', 'device_not_found', 'another tenant''s device looks absent');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'ds', 'getinfo', 'tap'), 'RD404', 'device_not_found', 'a stock device looks absent to a tenant');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'setparam 2004:1.2.3.4', 'tap'), 'RD403', 'command_not_allowed', 'tenants cannot send configuration verbs');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'viewer_a', :'a', :'da', 'getinfo', 'tap'), 'RD403', 'permission_denied', 'viewer lacks commands_send');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_b', :'a', :'da', 'getinfo', 'tap'), 'RD403', 'not_a_member', 'owner of B is not a member of A');

set role rada_listener;
select is((select id from devices.next_queued_command(:'da')), :'c1'::bigint, 'next_queued_command returns the oldest queued');
select is(devices.mark_command_sent(:'c1'), true, 'queued becomes sent');
select is((select count(*) from devices.next_queued_command(:'da')), 0::bigint, 'nothing is offered while one is in flight');
reset role;
select devices.enqueue_command(:'owner_a', :'a', :'da', 'getgps', 'tap') as c2 \gset
set role rada_listener;
select is((select count(*) from devices.next_queued_command(:'da')), 0::bigint, 'a second queued command still waits');
select tap.throws_hint(format('select devices.mark_command_sent(%s)', :'c2'), 'RD409', 'command_in_flight', 'a second send for the same IMEI is refused');
select is(devices.mark_command_answered(:'c1', 'INI:2019/7/22'), true, 'sent becomes answered');
reset role;
select is((select (status, response, answered_at is not null) from devices.commands where id = :'c1'), ('answered'::text, 'INI:2019/7/22'::text, true), 'answer is stored');
set role rada_listener;
select is((select id from devices.next_queued_command(:'da')), :'c2'::bigint, 'the queue moves on');
select is(devices.mark_command_answered(:'c2', 'x'), false, 'a queued command cannot be answered');
select is(devices.mark_command_timeout(:'c2'), false, 'a queued command cannot time out');
select is(devices.mark_command_sent(:'c2'), true, 'second command is sent');
select is(devices.mark_command_timeout(:'c2'), true, 'sent becomes timeout');
select is(devices.mark_command_sent(999999999), false, 'unknown id is a silent no-op');
select tap.throws_hint(format('select devices.mark_command_answered(%s, %L)', :'c1', repeat('x', 65537)), 'RD400', 'response_too_long', 'over-long response is refused');
reset role;

select devices.enqueue_command(:'owner_a', :'a', :'da', 'getver', 'tap') as c3 \gset
set role rada_listener;
select is(devices.expire_queued(now() + interval '1 second'), 1::integer, 'expire_queued expires the old queued command');
reset role;
select is((select status from devices.commands where id = :'c3'), 'expired', 'and it is marked expired');

select devices.enqueue_command(:'super', null, :'ds', 'setparam 2004:1.2.3.4', 'cli') as cs \gset
select is((select (tenant_id is null, command) from devices.commands where id = :'cs'), (true, 'setparam 2004:1.2.3.4'::text), 'staff may send any verb to a stock device');
select tap.throws_hint(format('select devices.enqueue_command(%L, null, %L, %L, %L)', :'support', :'da', 'getinfo', 'cli'), 'RD403', 'permission_denied', 'support lacks inventory_edit');
select tap.throws_hint(format('select devices.enqueue_command(%L, null, %L, %L, %L)', :'super', '000000000000000', 'getinfo', 'cli'), 'RD404', 'device_unknown', 'unknown IMEI for staff');
select tap.throws_hint(format('select devices.enqueue_command(%L, null, %L, %L, %L)', :'super', :'dr', 'getinfo', 'cli'), 'RD409', 'device_retired', 'retired device refuses commands');


select devices.enqueue_command(:'owner_a', :'a', :'da', 'getstatus', 'tap') as c4 \gset
select tap.throws_hint(format('select devices.cancel_command(%L, %s)', :'owner_b', :'c4'), 'RD404', 'command_not_found', 'a non-member cannot see the command');
select tap.throws_hint(format('select devices.cancel_command(%L, %s)', :'viewer_a', :'c4'), 'RD403', 'permission_denied', 'a viewer sees it but cannot cancel');
select is((select command from devices.get_command(:'viewer_a', :'c4')), 'getstatus', 'a viewer can read it');
select tap.throws_hint(format('select * from devices.get_command(%L, %s)', :'owner_b', :'cs'), 'RD404', 'command_not_found', 'a tenant user cannot see a stock command');
select is(devices.cancel_command(:'owner_a', :'c4'), true, 'the owner cancels a queued command');
select is(devices.cancel_command(:'owner_a', :'c4'), false, 'cancelling again returns false');
select is(devices.cancel_command(:'super', :'cs'), true, 'staff cancel a stock command');
select is((select count(*) from devices.list_commands(:'super', :'da', 10)), 4::bigint, 'staff list commands per IMEI');
select tap.throws_hint(format('select * from devices.list_commands(%L, null, 10)', :'owner_a'), 'RD403', 'not_staff', 'tenant users cannot list across inventory');

set role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from devices.commands), 4::bigint, 'RLS as rada_owner shows only tenant A commands');
reset role;

select * from finish();
