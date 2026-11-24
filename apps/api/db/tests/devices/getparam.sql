-- A tenant's getparam reads only the parameters on devices.tenant_readable_params, never a tracker's access secrets
-- (3003 SMS login, 3004 SMS password, 802 Bluetooth PIN); staff are not limited.
select plan(14);

select tap.mk_tenant('A') as a \gset
select tap.mk_premium(:'a');
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239564300') as da \gset
select tap.mk_device(:'da', :'a', 'assigned', 'KDA 043A');

select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam 3004', 'tap'),
                       'RD403', 'param_not_allowed', 'a tenant cannot read the SMS password');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam 3003', 'tap'),
                       'RD403', 'param_not_allowed', 'nor the SMS login');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam 802', 'tap'),
                       'RD403', 'param_not_allowed', 'nor the Bluetooth PIN');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam 2001;3004', 'tap'),
                       'RD403', 'param_not_allowed', 'nor hide one behind an open parameter');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam 03004', 'tap'),
                       'RD403', 'param_not_allowed', 'nor write it with a leading zero');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam 2001,3004', 'tap'),
                       'RD403', 'param_not_allowed', 'ids are separated by semicolons and nothing else');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam', 'tap'),
                       'RD403', 'param_not_allowed', 'getparam names at least one parameter');
select tap.throws_hint(format('select devices.enqueue_command(%L, %L, %L, %L, %L)', :'owner_a', :'a', :'da', 'getparam 4000', 'tap'),
                       'RD403', 'param_not_allowed', 'a parameter nobody opened stays closed');

select ok(devices.enqueue_command(:'owner_a', :'a', :'da', 'getparam 2001', 'tap') > 0, 'an open parameter is read');
select ok(devices.enqueue_command(:'owner_a', :'a', :'da', 'GETPARAM 800; 1002', 'tap') > 0,
          'and several, in any case and with spaces around them');
select ok(devices.enqueue_command(:'super', null, :'da', 'getparam 3004', 'tap') > 0, 'staff may read any parameter');

select throws_ok('insert into devices.tenant_readable_params(param_id, note) values (3004, ''sms password'')', '23514',
                 null, 'the policy table refuses the SMS password');
select throws_ok('insert into devices.tenant_readable_params(param_id, note) values (802, ''bluetooth pin'')', '23514',
                 null, 'and the Bluetooth PIN');
select lives_ok('insert into devices.tenant_readable_params(param_id, note) values (65535, ''a test parameter'')',
                'staff policy may open another parameter');

select * from finish();
