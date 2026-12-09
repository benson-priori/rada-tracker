-- identity.user_merge: two rows that are the same person become one account holding every role, every reference and
-- every credential either row had; uniqueness-settled rows keep the kept row's; the dropped row's contacts are freed.
select plan(21);

select tap.mk_user('staff', 'super') as boss \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('owner_user') as keep \gset
select tap.mk_user('staff', 'ops') as drop_u \gset
select tap.mk_user('owner_user') as bystander \gset
select tap.mk_tenant('merge fleet a') as ten_a \gset
select tap.mk_tenant('merge fleet b') as ten_b \gset

update identity.users set email = 'keep-tap@rada.example', trusted_from = now() - interval '10 days'
where id = :'keep'::uuid;
update identity.users set password_hash = tap.hash('pw-drop'), trusted_from = now() - interval '1 hour'
where id = :'drop_u'::uuid;
select email as drop_email from identity.users where id = :'drop_u'::uuid \gset
select phone as keep_phone from identity.users where id = :'keep'::uuid \gset

select tap.mk_member(:'ten_a'::uuid, :'keep'::uuid, 'owner');
select tap.mk_member(:'ten_a'::uuid, :'drop_u'::uuid, 'manager');
select tap.mk_member(:'ten_b'::uuid, :'drop_u'::uuid, 'member');
select session_id as s_drop from identity.session_create(:'drop_u', 'staff', tap.hash('merge-at-1'), tap.hash('merge-rt-1'),
    now() + interval '15 minutes', 1800, now() + interval '12 hours', null, false, '1.2.3.4', 'tap-ua') \gset

-- The gate is the same staff gate as every other staff-only write.
select tap.throws_hint(format('select identity.user_merge(%L, %L, %L)', :'bystander', :'keep', :'drop_u'),
                       'RD403', 'not_staff', 'a non-staff actor cannot merge');
select tap.throws_hint(format('select identity.user_merge(%L, %L, %L)', :'ops', :'keep', :'drop_u'),
                       'RD403', 'permission_denied', 'staff without staff_manage cannot merge');
select tap.throws_hint(format('select identity.user_merge(%L, %L, %L)', :'boss', :'keep', :'keep'),
                       'RD400', 'same_user', 'a row cannot be merged into itself');
select tap.throws_hint(format('select identity.user_merge(%L, %L, %L)', :'boss', gen_random_uuid(), :'drop_u'),
                       'RD404', 'user_unknown', 'an unknown row is refused');
select tap.throws_hint(format('select identity.user_merge(%L, %L, %L, %L)', :'boss', :'keep', :'drop_u', 'nobody@tap.invalid'),
                       'RD400', 'email_not_held', 'a merge cannot set an email neither row held');
select tap.throws_hint(format('select identity.user_merge(%L, %L, %L, null, %L)', :'boss', :'keep', :'drop_u', '+254700000000'),
                       'RD400', 'phone_not_held', 'a merge cannot set a phone neither row held');

select identity.user_merge(:'boss'::uuid, :'keep'::uuid, :'drop_u'::uuid, :'drop_email', null);

select is((select count(*) from identity.users where id = :'drop_u'::uuid), 0::bigint, 'the dropped row is gone');
select is((select array_agg(kind order by kind) from identity.user_roles where user_id = :'keep'::uuid),
          array['owner_user', 'staff']::text[], 'the kept row holds both kinds');
select is((select role from identity.user_roles where user_id = :'keep'::uuid and kind = 'staff'), 'ops',
          'and carries the dropped row''s staff role');
select is((select email from identity.users where id = :'keep'::uuid), :'drop_email',
          'the merged account carries the email asked for, freed by the delete');
select is((select phone from identity.users where id = :'keep'::uuid), :'keep_phone',
          'and keeps its own phone, which the dropped row did not have');
select ok((select password_hash from identity.users where id = :'keep'::uuid) = tap.hash('pw-drop'),
          'the credential the kept row lacked is carried over, so office sign-in survives');
select ok((select trusted_from from identity.users where id = :'keep'::uuid) > now() - interval '2 hours',
          'the later trusted_from wins, so a merge never shortens the 72 hours of staff_trusted');

-- Uniqueness-settled references: the kept row's survives, and one it did not hold moves across.
select is((select count(*) from tenancy.memberships where user_id = :'keep'::uuid and tenant_id = :'ten_a'::uuid),
          1::bigint, 'one membership per tenant survives the merge');
select is((select role from tenancy.memberships where user_id = :'keep'::uuid and tenant_id = :'ten_a'::uuid), 'owner',
          'and it is the kept row''s, not the dropped row''s');
select is((select role from tenancy.memberships where user_id = :'keep'::uuid and tenant_id = :'ten_b'::uuid), 'member',
          'a membership only the dropped row held moves to the kept row');

-- Plain references are re-pointed from the catalogue; sessions are one of them, then revoked.
select is((select user_id from identity.sessions where id = :'s_drop'::uuid), :'keep'::uuid,
          'a reference with no uniqueness is re-pointed at the kept row');
select ok((select revoked_at is not null from identity.sessions where id = :'s_drop'::uuid),
          'every session of the merged account is revoked, because its permissions changed');

select ok(exists (select 1 from identity.user_permissions(:'keep'::uuid) p where p = 'customers_view')
          and exists (select 1 from identity.user_permissions(:'keep'::uuid) p where p = 'cash_record'),
          'the merged account holds the staff and the owner permissions at once');
select is((select meta->>'dropped' from audit.log where actor = :'boss'::uuid and what = 'identity.user_merged'),
          :'drop_u'::text, 'the merge is audited');

-- identity.user_merge names every referencing column instead of building statements at run time, so this is what
-- keeps the list complete: add a table that references identity.users and this fails until the procedure lists it.
select is_empty($$
    select n.nspname || '.' || c.relname || '.' || a.attname
    from pg_constraint k
    join pg_class c on c.oid = k.conrelid
    join pg_namespace n on n.oid = c.relnamespace
    join pg_attribute a on a.attrelid = k.conrelid and a.attnum = any(k.conkey)
    where k.confrelid = 'identity.users'::regclass and k.contype = 'f'
    except
    select unnest(array[
        'alerts.alerts.acknowledged_by', 'alerts.alerts.resolved_by', 'alerts.notifications.user_id',
        'alerts.settings.rules_updated_by', 'alerts.settings.updated_by', 'alerts.tenant_caps.updated_by',
        'billing.approval_rules.set_by', 'billing.approval_votes.staff_id', 'billing.approvals.requested_by',
        'billing.credit_notes.created_by', 'billing.package_terms.set_by', 'billing.receipts.recorded_by',
        'billing.reconciliations.by_user', 'billing.refunds.recorded_by', 'billing.subscriptions.set_by',
        'billing.tenant_prices.set_by', 'core.collection_shortcodes.added_by',
        'core.collection_shortcodes.advertise_approved_by', 'core.collection_shortcodes.advertise_asked_by',
        'core.collection_shortcodes.retire_approved_by', 'core.collection_shortcodes.retire_asked_by',
        'core.sms_wording_versions.updated_by', 'core.sms_wordings.updated_by', 'devices.commands.actor',
        'fleet.named_stage_versions.changed_by', 'fleet.named_stages.created_by', 'fleet.named_stages.updated_by',
        'fleet.stage_catalogues.updated_by', 'fleet.stage_name_settings.updated_by',
        'fleet.stage_suggestions.decided_by', 'fleet.stage_suggestions.suggested_by', 'fleet.vehicle_devices.linked_by',
        'fleet.vehicle_payment_targets.set_by', 'fleet.zone_overrides.decided_by', 'fleet.zone_sets.created_by',
        'identity.deletion_requests.decided_by', 'identity.deletion_requests.user_id', 'identity.devices.user_id',
        'identity.phone_auto_approvals.set_by', 'identity.phone_auto_approvals.user_id',
        'identity.phone_changes.user_id', 'identity.pins.user_id', 'identity.sessions.user_id',
        'identity.staff_logins_pending.user_id', 'identity.staff_password_links.issued_by',
        'identity.staff_password_links.user_id', 'identity.user_roles.user_id',
        'install.job_check_starts.by_user', 'install.job_checks.by_user', 'install.job_photos.by_user',
        'install.jobs.created_by', 'install.requests.created_by', 'install.technicians.user_id',
        'payments.assignments.by_user', 'payments.cash_handins.by_user', 'tenancy.invites.accepted_by',
        'tenancy.invites.invited_by', 'tenancy.memberships.user_id', 'tenancy.ownership_transfers.confirmed_by',
        'tenancy.ownership_transfers.from_user', 'tenancy.ownership_transfers.to_user',
        'tenancy.support_grants.granted_by', 'trips.engine_thresholds.created_by',
        'trips.noise_visibility.updated_by', 'trips.rules_adoptions.set_by', 'trips.tenant_engine.updated_by'])
$$, 'user_merge lists every column that references identity.users; add a new one to the procedure and to this list');

select * from finish();
