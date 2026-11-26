-- tenancy.customer_update: the fleet name and the owner's name and email change together; the phone never does.
select plan(9);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('owner_user') as other \gset
select (tenancy.tenant_create(:'ops', 'sacco', 'Before Sacco', :'owner')).id as t \gset
select phone as phone_before from identity.users where id = :'owner' \gset
update identity.users set email = 'taken@tap.invalid' where id = :'other';

select tap.throws_hint(format('select tenancy.customer_update(%L, %L, %L, %L, %L)', :'owner', :'t', 'X', 'Y', null),
                       'RD403', 'not_staff', 'a customer cannot edit a customer');
select tap.throws_hint(format('select tenancy.customer_update(%L, %L, %L, %L, %L)', :'ops', gen_random_uuid(), 'X', 'Y', null),
                       'RD404', 'tenant_not_found', 'an unknown tenant is refused');
select tap.throws_hint(format('select tenancy.customer_update(%L, %L, %L, %L, %L)', :'ops', :'t', '  ', 'Y', null),
                       'RD400', 'name_invalid', 'a blank fleet name is refused');
select tap.throws_hint(format('select tenancy.customer_update(%L, %L, %L, %L, %L)', :'ops', :'t', 'X', 'Y', 'not-an-email'),
                       'RD400', 'email_invalid', 'a malformed email is refused');
select tap.throws_hint(format('select tenancy.customer_update(%L, %L, %L, %L, %L)', :'ops', :'t', 'X', 'Y', ' Taken@Tap.Invalid '),
                       'RD409', 'email_in_use', 'another user''s email is refused, whatever its case');

select tenancy.customer_update(:'ops', :'t', ' After Sacco ', ' New Name ', ' New@Tap.Invalid ');
select is((select name from tenancy.tenants where id = :'t'), 'After Sacco', 'the fleet name is trimmed and saved');
select is((select name || '|' || email from identity.users where id = :'owner'), 'New Name|new@tap.invalid',
          'the owner name is saved and the email lower-cased');
select is((select phone from identity.users where id = :'owner'), :'phone_before', 'the phone is unchanged');
select is((select count(*) from audit.log where tenant = :'t' and what = 'tenancy.customer_updated'
           and meta #>> '{before,name}' = 'Before Sacco' and meta #>> '{after,name}' = 'After Sacco'),
          1::bigint, 'one audit row carries before and after');

select * from finish();
