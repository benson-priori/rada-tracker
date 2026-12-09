-- Structural rules from db/REVIEW.md, checked against the catalogue so a reviewer does not have to.
select plan(16);

create temp view rada_functions as
    select p.oid, n.nspname || '.' || p.proname as name, p.prosecdef, p.proconfig, p.prosrc, p.prorettype, p.proowner,
           (select lanname from pg_language l where l.oid = p.prolang) as lang
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname in ('core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry', 'trips',
                        'payments', 'alerts', 'billing', 'reports');

select is(
    (select string_agg(name, ', ' order by name) from rada_functions
     where prorettype <> 'trigger'::regtype
       and not exists (select 1 from unnest(proconfig) c where c like 'search_path=pg_catalog%')),
    null, 'every function pins search_path starting with pg_catalog (trigger functions excepted)');

select is(
    (select string_agg(name, ', ' order by name) from rada_functions where proowner <> 'rada_owner'::regrole),
    null, 'every function is owned by rada_owner');

select is(
    (select string_agg(n.nspname || '.' || c.relname, ', ' order by 1)
     from pg_class c join pg_namespace n on n.oid = c.relnamespace
     where c.relkind in ('r', 'p') and n.nspname in ('core', 'audit', 'identity', 'tenancy', 'devices', 'install',
           'fleet', 'telemetry', 'trips', 'payments', 'alerts', 'billing', 'reports')
       and c.relowner <> 'rada_owner'::regrole),
    null, 'every table is owned by rada_owner');

select is(
    (select string_agg(n.nspname || '.' || c.relname, ', ' order by 1)
     from pg_class c
     join pg_namespace n on n.oid = c.relnamespace
     join pg_attribute a on a.attrelid = c.oid and a.attname in ('tenant_id', 'tenant') and not a.attisdropped
     where c.relkind in ('r', 'p') and not c.relispartition
       and n.nspname in ('core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry', 'trips',
                         'payments', 'alerts', 'billing', 'reports')
       and not (c.relrowsecurity and c.relforcerowsecurity)),
    null, 'every table with a tenant column has row level security enabled and forced');

select is(
    (select string_agg(n.nspname || '.' || c.relname, ', ' order by 1)
     from pg_class c
     join pg_namespace n on n.oid = c.relnamespace
     where c.relkind in ('r', 'p') and c.relrowsecurity and not c.relispartition
       and n.nspname not in ('tap', 'public', 'pg_catalog', 'information_schema')
       and not exists (select 1 from pg_policy pol where pol.polrelid = c.oid)),
    null, 'every table with row level security has at least one policy');

create temp view policy_settings as
    select n.nspname || '.' || c.relname || ' ' || pol.polname as name,
           regexp_replace(coalesce(pg_get_expr(pol.polqual, pol.polrelid), '') || ' '
                          || coalesce(pg_get_expr(pol.polwithcheck, pol.polrelid), ''),
                          'SELECT (\(NULLIF\()?current_setting\(', '', 'g') as per_row
    from pg_policy pol
    join pg_class c on c.oid = pol.polrelid
    join pg_namespace n on n.oid = c.relnamespace
    where n.nspname in ('core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry', 'trips',
                        'payments', 'alerts', 'billing', 'reports');

select is(
    (select string_agg(name, ', ' order by name) from policy_settings where per_row like '%current_setting(%'),
    null, 'every policy reads each setting through a scalar subquery, evaluated once per statement');

select ok((select count(*) from policy_settings) >= 44, 'and the check sees the policies it is meant to read');

create temp table policy_form(tenant_id uuid, tenant uuid);
create policy tenant_rows on policy_form as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
create policy audit_rows on policy_form as permissive for all to public
    using ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant is null
           or tenant = (select nullif(current_setting('app.tenant_id', true), '')::uuid))
    with check ((select current_setting('app.bypass_rls', true)) = 'on'
           or tenant is null
           or tenant = (select nullif(current_setting('app.tenant_id', true), '')::uuid));

create temp view policy_forms as
    select n.nspname || '.' || c.relname || ' ' || pol.polname as name,
           pol.polname = 'tenant_rows' and pol.polcmd = '*' and pol.polpermissive and pol.polroles = '{0}'
           and pg_get_expr(pol.polqual, pol.polrelid) is not distinct from f.form
           and pg_get_expr(pol.polwithcheck, pol.polrelid) is not distinct from f.form as canonical
    from pg_policy pol
    join pg_class c on c.oid = pol.polrelid
    join pg_namespace n on n.oid = c.relnamespace
    cross join lateral (
        select pg_get_expr(p.polqual, p.polrelid) as form
        from pg_policy p
        where p.polrelid = 'pg_temp.policy_form'::regclass
          and p.polname = case when (n.nspname, c.relname) = ('audit', 'log') then 'audit_rows'
                               else 'tenant_rows' end) f
    where n.nspname in ('core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry', 'trips',
                        'payments', 'alerts', 'billing', 'reports');

select is(
    (select string_agg(name, ', ' order by name) from policy_forms where not canonical),
    null, 'every policy is tenant_rows for all roles in the one form, the bypass or the row''s tenant, and only '
          'audit.log''s also passes a row with no tenant');

alter policy tenant_rows on billing.receipts
    using (tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
select is(
    (select string_agg(name, ', ' order by name) from policy_forms where not canonical),
    'billing.receipts tenant_rows', 'and names a policy that drops the bypass');

alter policy tenant_rows on trips.trips
    using (current_setting('app.bypass_rls', true) = 'on'
           or tenant_id = (select nullif(current_setting('app.tenant_id', true), '')::uuid));
select is(
    (select string_agg(name, ', ' order by name) from policy_settings where per_row like '%current_setting(%'),
    'trips.trips tenant_rows', 'and names a policy that calls current_setting per row');

select is(
    (select string_agg(name, ', ' order by name) from rada_functions
     where prosecdef and lang = 'plpgsql'
       and name not in ('identity.actor_kind', 'core.events_claim', 'core.events_ack', 'core.events_rebase',
                        'core.job_prune_events', 'fleet.place_cache_put', 'fleet.job_prune_place_cache',
                        'core.events_register', 'core.events_park', 'core.events_unpark',
                        'core.events_claim_unparked', 'core.events_parked_done', 'core.events_retire',
                        'devices.note_rejected', 'devices.job_prune_rejected', 'devices.get_profile',
                        'telemetry.partition_status', 'telemetry.job_ensure_partitions',
                        'core.security_alert', 'identity.budget_hit', 'identity.deletion_request_open',
                        'identity.job_prune_login_events',
                        'identity.job_prune_rate_limits', 'identity.email_otp_issue', 'identity.email_otp_verify',
                        'identity.otp_issue', 'identity.otp_verify',
                        'identity.phone_change_begin', 'identity.phone_change_complete',
                        'identity.pin_device_lockout', 'identity.pin_device_register', 'identity.pin_devices_list',
                        'identity.pin_reset', 'identity.pin_set_first', 'identity.pin_verify_begin',
                        'identity.pin_verify_end',
                        'identity.push_token_clear', 'identity.push_token_disable', 'identity.push_token_set',
                        'identity.rate_limit_clear', 'identity.rate_limit_hit', 'identity.revoke_sessions_of',
                        'identity.session_create',
                        'identity.session_refresh', 'identity.session_revoke', 'identity.sessions_list',
                        'identity.sessions_revoke_all', 'identity.staff_login_otp_create',
                        'identity.staff_login_otp_verify', 'identity.staff_login_pending_consume',
                        'identity.staff_login_pending_create', 'identity.staff_password_set',
                        'identity.staff_password_link_peek', 'identity.staff_password_link_redeem',
                        'identity.staff_password_verify_end', 'identity.staff_totp_accept',
                        'identity.staff_totp_set', 'identity.stepup_code_issue', 'identity.stepup_code_verify',
                        'identity.stepup_email_issue', 'identity.stepup_grant', 'identity.user_get', 'identity.users_sync_role',
                        'identity.staff_role_of', 'identity.holds_kind')
       and prosrc not like '%set_config(''app.bypass_rls''%'
       and prosrc not like '%assert_member(%'
       and prosrc not like '%assert_staff(%'
       and prosrc not like '%visible_command(%'
       and prosrc not like '%visible_device(%'
       and prosrc not like '%visible_vehicle(%'
       and prosrc not like '%visible_job(%'
       and prosrc not like '%jobs_scope(%'
       and prosrc not like '%unmatched_access(%'
       and prosrc not like '%visible_alert(%'
       and prosrc not like '%visible_learned_place(%'
       and prosrc not like '%suggestable_zone(%'
       and prosrc not like '%visible_trip(%'
       and prosrc not like '%assert_billing_reader(%'
       and prosrc not like '%visible_invoice(%'
       and prosrc not like '%approver_actions(%'),
    null, 'every security definer procedure establishes its RLS context at entry (allowlist: no tenant table touched)');

select is(
    (select string_agg(name, ', ' order by name) from rada_functions
     where prosrc ~* '(^|[^a-z_])execute[[:space:]]'
       and name not in ('telemetry.job_ensure_partitions', 'telemetry.job_apply_retention', 'core.table_counts')),
    null, 'dynamic SQL only in the signed partition jobs and table_counts');

select lives_ok('select core.assert_rada_owned()', 'the migrator''s ownership guard passes on a migrated database');
alter table core.proc_versions owner to current_user;
select throws_like('select core.assert_rada_owned()', '1 objects in the Rada schemas are not owned by rada_owner%',
                   'and refuses one whose objects belong to the restoring admin, as after pg_restore --no-owner');

select lives_ok('select core.assert_no_public_execute()', 'the drill''s PUBLIC check passes on a migrated database');
grant execute on function core.operating_day(timestamptz) to public;
select throws_like('select core.assert_no_public_execute()',
                   '1 functions in the Rada schemas are executable by PUBLIC (first: core.operating_day(timestamp with time zone))%',
                   'and refuses one where PUBLIC can execute a function, as after a restore without privileges');

select * from finish();
