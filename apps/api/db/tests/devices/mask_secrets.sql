-- A tracker's access secrets (3003 SMS login, 3004 SMS password, 802 Bluetooth PIN) never come back from a command
-- read, and are stored in clear only while the command waits for the listener to send it as written. The values are
-- drawn at random, so no secret-shaped literal sits in the file.
select plan(24);

select substr(md5(random()::text), 1, 4) as login, substr(md5(random()::text), 1, 5) as pw,
       (1000 + floor(random() * 9000))::int as pin \gset
select format('setparam 3003:%s;3004:%s', :'login', :'pw') as creds \gset

select is(devices.mask_secrets(:'creds'), 'setparam 3003:***;3004:***', 'setparam login and password are masked');
select is(devices.mask_secrets(format('Param ID:3004 Value:%s', :'pw')), 'Param ID:3004 Value:***', 'a getparam answer is masked');
select is(devices.mask_secrets(format('setparam 800:0;802:%s;803:1', :'pin')), 'setparam 800:0;802:***;803:1', 'the Bluetooth PIN is masked, its neighbours are not');
select is(devices.mask_secrets(format('setparam 2004:1.2.3.4;3004:%s;2005:5027', :'pw')), 'setparam 2004:1.2.3.4;3004:***;2005:5027', 'only the secret in a mixed command is masked');
select is(devices.mask_secrets('setparam 13003:7;30040:8;1802:9'), 'setparam 13003:7;30040:8;1802:9', 'longer parameter ids that contain the digits are left alone');
select is(devices.mask_secrets('setparam 3004:'), 'setparam 3004:', 'clearing a password has no value to mask');
select is(devices.mask_secrets(null), null, 'null stays null');
select is(devices.mask_secrets('setparam 3003:***;3004:***'), 'setparam 3003:***;3004:***', 'masking twice changes nothing');

select tap.mk_tenant('A') as a \gset
select tap.mk_premium(:'a');
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.luhn_imei('35400239564100') as da \gset
select tap.luhn_imei('35400239564200') as ds \gset
select tap.mk_device(:'da', :'a', 'assigned', 'KDA 041A');
select tap.mk_device(:'ds');

select devices.enqueue_command(:'super', null, :'ds', :'creds', 'tap') as cs \gset
select is((select command from devices.commands where id = :'cs'), :'creds', 'a queued command is stored as written');
select is((select command from devices.next_queued_command(:'ds')), :'creds', 'so the listener sends it as written');
select is((select command from devices.list_commands(:'support', :'ds', 10)), 'setparam 3003:***;3004:***', 'the staff command list masks it');
select is((select command from devices.get_command(:'super', :'cs')), 'setparam 3003:***;3004:***', 'one command read by staff masks it');
select is((select meta->>'command' from audit.log where what = 'devices.command_enqueued' and (meta->>'command_id')::bigint = :'cs'),
          'setparam 3003:***;3004:***', 'the audit row of the enqueue holds it masked');
select devices.mark_command_sent(:'cs');
select is((select command from devices.commands where id = :'cs'), 'setparam 3003:***;3004:***', 'once sent the stored text is masked');
select devices.mark_command_answered(:'cs', format('New value 3003:%s;3004:%s;', :'login', :'pw'));
select is((select response from devices.commands where id = :'cs'), 'New value 3003:***;3004:***;', 'the tracker''s answer is stored masked');
select is((select response from devices.get_command(:'super', :'cs')), 'New value 3003:***;3004:***;', 'and read masked');

select devices.enqueue_command(:'super', null, :'da', 'getparam 3004', 'tap') as cg \gset
select devices.mark_command_sent(:'cg');
select devices.mark_command_answered(:'cg', format('Param ID:3004 Value:%s', :'pw'));
select is((select response from devices.commands where id = :'cg'), 'Param ID:3004 Value:***', 'staff reading a password store no password');

select devices.enqueue_command(:'super', null, :'ds', format('setparam 802:%s', :'pin'), 'tap') as cc \gset
select devices.cancel_command(:'super', :'cc');
select is((select (status, command) from devices.commands where id = :'cc'), ('cancelled'::text, 'setparam 802:***'::text), 'a cancelled command is masked');
select devices.enqueue_command(:'super', null, :'ds', format('setparam 3004:%s', :'pw'), 'tap') as ce \gset
select devices.expire_queued(now() + interval '1 second');
select is((select (status, command) from devices.commands where id = :'ce'), ('expired'::text, 'setparam 3004:***'::text), 'an expired command is masked');
select devices.enqueue_command(:'super', null, :'da', format('setparam 3003:%s', :'login'), 'tap') as cx \gset
select devices.mark_command_sent(:'cx');
select devices.mark_command_timeout(:'cx');
select is((select (status, command) from devices.commands where id = :'cx'), ('timeout'::text, 'setparam 3003:***'::text), 'a command that times out stays masked');

select devices.enqueue_command(:'super', null, :'ds', :'creds', 'tap') as cq \gset
alter table devices.commands disable trigger commands_mask;
update devices.commands set command = :'creds', response = format('Param ID:802 Value:%s', :'pin') where id = :'cs';
alter table devices.commands enable trigger commands_mask;
select is(devices.scrub_command_secrets(), 1, 'the scrub masks a row stored in clear before the trigger');
select is((select (command, response) from devices.commands where id = :'cs'),
          ('setparam 3003:***;3004:***'::text, 'Param ID:802 Value:***'::text), 'both its text and its answer');
select is((select command from devices.commands where id = :'cq'), :'creds', 'and leaves a queued command as written');
select is(devices.scrub_command_secrets(), 0, 'a second scrub changes nothing');

select * from finish();
