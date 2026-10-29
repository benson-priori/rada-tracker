-- install.technician_upsert as a full replace: every field stated, nothing widened or revived by omission, every
-- error code, the wrong role, a repeat, and the audit trail.
select plan(16);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_user('owner_user') as owner \gset
select tap.mk_user('technician') as tech \gset

select is((install.technician_upsert(:'ops', :'tech', ' Acme Installers ', array[:'a'::uuid], false)).employer,
          'Acme Installers', 'staff record a technician, the employer trimmed');
select is((select fleets_allowed::text || '/' || active from install.technicians where user_id = :'tech'),
          format('{%s}/false', :'a'), 'with the fleets and the flag they stated');
select is((install.technician_upsert(:'ops', :'tech', 'Acme Installers Ltd', array[:'a'::uuid], false)).active,
          false, 'a rename that states the stored fields keeps the technician inactive');
select is((select fleets_allowed from install.technicians where user_id = :'tech'), array[:'a'::uuid],
          'and on the one tenant');
select is((select count(*) from install.technicians where user_id = :'tech'), 1::bigint,
          'a second call updates the one row');
select throws_ok(format('select install.technician_upsert(%L, %L, %L)', :'ops', :'tech', 'Acme'), '42883', null,
                 'leaving the fleets and the flag out is not a call that exists, so nothing is reset by omission');
select is((install.technician_upsert(:'ops', :'tech', 'Acme Installers Ltd', null, true)).fleets_allowed, null::uuid[],
          'null states every tenant');
select tap.throws_hint(format('select install.technician_upsert(%L, %L, %L, %L, true)', :'ops', :'tech', 'Acme', '{}'),
                       'RD400', 'fleets_invalid', 'an empty list is refused rather than read as every tenant');
select tap.throws_hint(format('select install.technician_upsert(%L, %L, %L, null, null)', :'ops', :'tech', 'Acme'),
                       'RD400', 'active_invalid', 'the flag must be stated');
select tap.throws_hint(format('select install.technician_upsert(%L, %L, %L, null, true)', :'ops', :'tech', ''),
                       'RD400', 'employer_invalid', 'an empty employer is refused');
select tap.throws_hint(format('select install.technician_upsert(%L, %L, %L, %L, true)', :'ops', :'tech', 'Acme',
                              array[gen_random_uuid()]),
                       'RD404', 'tenant_not_found', 'a tenant that does not exist is refused');
select tap.throws_hint(format('select install.technician_upsert(%L, %L, %L, null, true)', :'ops', :'owner', 'Acme'),
                       'RD404', 'user_unknown', 'only a technician user can be recorded');
select tap.throws_hint(format('select install.technician_upsert(%L, %L, %L, null, true)', :'support', :'tech', 'Acme'),
                       'RD403', 'permission_denied', 'support staff cannot edit technicians');
select tap.throws_hint(format('select install.technician_upsert(%L, %L, %L, null, true)', :'owner', :'tech', 'Acme'),
                       'RD403', 'not_staff', 'an owner cannot');
select is((select (meta -> 'old' ->> 'active') || '/' || (meta -> 'new' -> 'fleets_allowed')::text from audit.log
           where what = 'install.technician_upserted' order by id desc limit 1),
          'false/null', 'the audit row keeps the old and the new values');
set role rada_worker;
select throws_ok(format('select install.technician_upsert(%L, %L, %L, null, true)', :'ops', :'tech', 'Acme'), '42501',
                 null, 'the worker cannot call it');
reset role;

select * from finish();
