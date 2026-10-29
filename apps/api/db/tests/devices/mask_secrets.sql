-- A tracker's access secrets (3003 SMS login, 3004 SMS password, 802 Bluetooth PIN) never come back from a command
-- read, staff or tenant, while the listener still sends the text as written.
select plan(14);

select is(devices.mask_secrets('setparam 3003:adm1;3004:pw9x2'), 'setparam 3003:***;3004:***', 'setparam login and password are masked');
select is(devices.mask_secrets('Param ID:3004 Value:pw9x2'), 'Param ID:3004 Value:***', 'a getparam answer is masked');
select is(devices.mask_secrets('setparam 800:0;802:5555;803:1'), 'setparam 800:0;802:***;803:1', 'the Bluetooth PIN is masked, its neighbours are not');
select is(devices.mask_secrets('setparam 2004:1.2.3.4;3004:pw9x2;2005:5027'), 'setparam 2004:1.2.3.4;3004:***;2005:5027', 'only the secret in a mixed command is masked');
select is(devices.mask_secrets('setparam 13003:7;30040:8;1802:9'), 'setparam 13003:7;30040:8;1802:9', 'longer parameter ids that contain the digits are left alone');
select is(devices.mask_secrets('setparam 3004:'), 'setparam 3004:', 'clearing a password has no value to mask');
select is(devices.mask_secrets(null), null, 'null stays null');

select tap.mk_tenant('A') as a \gset
select tap.mk_premium(:'a');
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239564100') as da \gset
select tap.luhn_imei('35400239564200') as ds \gset
select tap.mk_device(:'da', :'a', 'assigned', 'KDA 041A');
select tap.mk_device(:'ds');

select devices.enqueue_command(:'super', null, :'ds', 'setparam 3003:adm1;3004:pw9x2', 'tap') as cs \gset
select is((select command from devices.commands where id = :'cs'), 'setparam 3003:adm1;3004:pw9x2', 'the stored text stays clear');
select is((select command from devices.next_queued_command(:'ds')), 'setparam 3003:adm1;3004:pw9x2', 'the listener sends it as written');
select is((select command from devices.list_commands(:'support', :'ds', 10)), 'setparam 3003:***;3004:***', 'the staff command list masks it');
select is((select command from devices.get_command(:'super', :'cs')), 'setparam 3003:***;3004:***', 'one command read by staff masks it');
select devices.mark_command_sent(:'cs');
select devices.mark_command_answered(:'cs', 'New value 3003:adm1;3004:pw9x2;');
select is((select response from devices.get_command(:'super', :'cs')), 'New value 3003:***;3004:***;', 'the tracker''s answer is masked');

select devices.enqueue_command(:'owner_a', :'a', :'da', 'getparam 3004', 'tap') as ct \gset
select devices.mark_command_sent(:'ct');
select devices.mark_command_answered(:'ct', 'Param ID:3004 Value:pw9x2');
select is((select response from devices.get_command(:'owner_a', :'ct')), 'Param ID:3004 Value:***', 'a tenant reading its own getparam sees no password');
select is((select response from devices.commands where id = :'ct'), 'Param ID:3004 Value:pw9x2', 'the stored answer stays clear');

select * from finish();
