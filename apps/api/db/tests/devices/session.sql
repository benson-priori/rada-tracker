-- Tracker sessions: accept, reject and count, online and offline transitions, peer guard, boot reset, role gates.
select plan(30);

select tap.mk_tenant('A') as a \gset
select tap.luhn_imei('35400239563100') as d1 \gset
select tap.luhn_imei('35400239563200') as d2 \gset
select tap.luhn_imei('35400239563300') as d3 \gset
select tap.luhn_imei('35400239563400') as unknown \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 001A');
select tap.mk_device(:'d2');
select tap.mk_device(:'d3', null, 'retired');

set role rada_listener;
select is(devices.session_started(:'d1', '10.0.0.1:1'), true, 'inventory device is accepted');
select is(devices.session_started(:'unknown', '10.0.0.9:1'), false, 'unknown IMEI is refused');
select is(devices.session_started(:'unknown', '10.0.0.9:2'), false, 'refused again');
select is(devices.session_started('abc', '10.0.0.9:3'), false, 'malformed handshake is refused');
select is(devices.session_started(:'d3', '10.0.0.9:4'), false, 'retired device is refused');
select is(devices.session_started(:'d2', '10.0.0.2:1'), true, 'stock device may connect for bench tests');
select throws_ok('select * from devices.devices', '42501', null, 'rada_listener cannot read the table');
reset role;

select is((select (online, status, peer, first_seen is not null) from devices.devices where imei = :'d1'), (true, 'online'::text, '10.0.0.1:1'::text, true), 'accepted device is online with peer and first_seen');
select is((select status from devices.devices where imei = :'d2'), 'stock', 'stock device keeps its status');
select is((select (attempts, peer) from devices.rejected_connections where imei = :'unknown'), (2, '10.0.0.9:2'::text), 'rejections are counted with the last peer');
select is((select attempts from devices.rejected_connections where imei = '!malformed'), 1, 'malformed input is counted in one bucket');
select is((select count(*) from devices.rejected_connections where imei = :'d3'), 1::bigint, 'retired device rejection is counted');
select is((select count(*) from core.events where aggregate = 'device:' || :'d1' and type = 'device.online'), 1::bigint, 'offline to online emits device.online');

select devices.session_started(:'d1', '10.0.0.1:2');
select is((select count(*) from core.events where aggregate = 'device:' || :'d1' and type = 'device.duplicate_session'), 1::bigint, 'second live session emits device.duplicate_session');
select is((select peer from devices.devices where imei = :'d1'), '10.0.0.1:2', 'newest peer wins');

insert into devices.commands(imei, tenant_id, command, source, status, sent_at) values (:'d1', :'a', 'getinfo', 'tap', 'sent', now()) returning id as cmd \gset
select devices.session_ended(:'d1', '10.0.0.1:1');
select is((select online from devices.devices where imei = :'d1'), true, 'an older peer cannot end the newer session');
select is((select status from devices.commands where id = :'cmd'), 'sent', 'and its command stays in flight');
select devices.session_ended(:'d1', '10.0.0.1:2');
select is((select (online, status) from devices.devices where imei = :'d1'), (false, 'offline'::text), 'the owning peer ends the session');
select is((select status from devices.commands where id = :'cmd'), 'timeout', 'its in-flight command times out');
select is((select count(*) from core.events where aggregate = 'device:' || :'d1' and type = 'device.offline'), 1::bigint, 'session end emits device.offline');

select devices.session_started(:'d1', '10.0.0.1:3');
insert into devices.commands(imei, tenant_id, command, source, status, sent_at) values (:'d1', :'a', 'getver', 'tap', 'sent', now()) returning id as cmd2 \gset
set role rada_listener;
select lives_ok('select devices.boot_reset()', 'boot_reset runs as rada_listener');
reset role;
select is((select count(*) from devices.devices where online), 0::bigint, 'boot_reset marks every device offline');
select is((select status from devices.commands where id = :'cmd2'), 'timeout', 'boot_reset times out in-flight commands');
select is((select meta->>'commands_timed_out' from audit.log where what = 'devices.boot_reset' order by id desc limit 1), '1', 'boot_reset is audited with counts');

update devices.rejected_connections set last_seen = now() - interval '40 days' where imei = '!malformed';
update devices.rejected_connections set last_seen = now() - interval '50 days' where imei = :'unknown';
select tap.throws_hint('select devices.job_prune_rejected(now() - interval ''30 days'', 0)', 'RD400', 'limit_invalid',
                       'the rejected prune refuses a limit under 1');
set role rada_worker;
select is(devices.job_prune_rejected(now() - interval '30 days', 1), 1, 'the rejected prune deletes at most the limit of stale rows');
reset role;
select is((select string_agg(imei, ',') from devices.rejected_connections where imei in (:'unknown', '!malformed')),
          '!malformed', 'the stalest goes first');
set role rada_worker;
select is(devices.job_prune_rejected(now() - interval '30 days', 1), 1, 'and the other on the next call');
select is(devices.job_prune_rejected(now() - interval '30 days'), 0, 'then nothing stale is left');
reset role;
select is((select string_agg(imei, ',') from devices.rejected_connections), :'d3', 'a row seen within the window is kept');

select * from finish();
