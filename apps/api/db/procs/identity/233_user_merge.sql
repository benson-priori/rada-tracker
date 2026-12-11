-- identity.user_merge: collapse two rows that are the same person into one account holding every role that person
-- holds. Moves every reference, role and credential from the dropped row onto the kept row, revokes the merged
-- account's sessions, then deletes the dropped row and settles the merged phone and email.
-- Callers: rada_api.
-- Parameters: p_actor (staff_manage), p_keep (the row that survives), p_drop (the row that goes), p_email and
-- p_phone (which contact the merged account keeps; null leaves the kept row's own and falls back to the dropped
-- row's where the kept row has none). A contact passed in must already belong to one of the two rows, so a merge
-- can never set an address the pair did not already hold.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 same_user, email_not_held,
-- phone_not_held; RD404 user_unknown.
-- Invariants: audited; one transaction; not reversible, so it runs once per pair. Every column that references
-- identity.users is listed here by name, with no dynamic SQL, so the whole merge is reviewable; the test
-- `tests/identity/user_merge.sql` compares this list against the catalogue, so adding a referencing table fails
-- that test until the column is added here. Where uniqueness allows only one of a thing and both rows hold one (a
-- PIN, a pending phone change, a phone auto-approval, an open deletion request, a technician record, a membership
-- of the same tenant, a vote on the same approval, the same once-only notification), the kept row's survives and
-- the dropped row's is discarded; an ownership transfer between the two rows is void once they are one person, so
-- it is discarded too. identity.user_roles is not re-pointed: the kinds are copied onto the kept row and the
-- dropped row's own rows go with it on delete. A credential is taken from the dropped row only where the kept row
-- has none, so the merged account keeps every way of signing in that either row had. The later trusted_from wins,
-- so a merge never shortens the 72 hours of identity.staff_trusted; the later cooling_until and staff_locked_until
-- win for the same reason. Every live session of the merged account is revoked, because the account the person
-- authenticated as no longer carries the same permissions.
create or replace function identity.user_merge(
    p_actor uuid, p_keep uuid, p_drop uuid, p_email text default null, p_phone text default null)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_keep identity.users;
    v_drop identity.users;
    v_email text;
    v_phone text;
begin
    perform identity.assert_staff(p_actor, 'staff_manage');
    if p_keep is null or p_drop is null or p_keep = p_drop then
        raise exception 'a merge needs two different users' using errcode = 'RD400', hint = 'same_user';
    end if;
    select * into v_keep from identity.users u where u.id = p_keep;
    if not found then
        raise exception 'unknown user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    select * into v_drop from identity.users u where u.id = p_drop;
    if not found then
        raise exception 'unknown user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_email is not null and p_email <> coalesce(v_keep.email, '') and p_email <> coalesce(v_drop.email, '') then
        raise exception 'email belongs to neither row' using errcode = 'RD400', hint = 'email_not_held';
    end if;
    if p_phone is not null and p_phone <> coalesce(v_keep.phone, '') and p_phone <> coalesce(v_drop.phone, '') then
        raise exception 'phone belongs to neither row' using errcode = 'RD400', hint = 'phone_not_held';
    end if;
    v_email := coalesce(p_email, v_keep.email, v_drop.email);
    v_phone := coalesce(p_phone, v_keep.phone, v_drop.phone);

    -- Uniqueness allows only one of each of these per user, so the kept row's survives.
    delete from identity.pins d where d.user_id = p_drop
        and exists (select 1 from identity.pins k where k.user_id = p_keep);
    delete from identity.phone_changes d where d.user_id = p_drop
        and exists (select 1 from identity.phone_changes k where k.user_id = p_keep);
    delete from identity.phone_auto_approvals d where d.user_id = p_drop
        and exists (select 1 from identity.phone_auto_approvals k where k.user_id = p_keep);
    delete from install.technicians d where d.user_id = p_drop
        and exists (select 1 from install.technicians k where k.user_id = p_keep);
    delete from identity.deletion_requests d where d.user_id = p_drop and d.status = 'open'
        and exists (select 1 from identity.deletion_requests k where k.user_id = p_keep and k.status = 'open');
    -- A first-password link names the account that goes; the merged account is sent a link of its own if it needs one.
    delete from identity.staff_password_links d where d.user_id = p_drop;
    delete from tenancy.memberships d where d.user_id = p_drop
        and exists (select 1 from tenancy.memberships k where k.user_id = p_keep and k.tenant_id = d.tenant_id);
    delete from billing.approval_votes d where d.staff_id = p_drop
        and exists (select 1 from billing.approval_votes k
                    where k.staff_id = p_keep and k.approval_id = d.approval_id);
    delete from alerts.notifications d where d.user_id = p_drop
        and exists (select 1 from alerts.notifications k where k.user_id = p_keep
                    and k.tenant_id is not distinct from d.tenant_id and k.channel = d.channel
                    and k.dedupe_key is not distinct from d.dedupe_key);
    -- A transfer between the two rows is a person handing a fleet to themselves once they are one account, and
    -- tenancy.ownership_transfers checks from_user <> to_user.
    delete from tenancy.ownership_transfers d
        where (d.from_user = p_drop and d.to_user = p_keep) or (d.from_user = p_keep and d.to_user = p_drop);

    update identity.pins set user_id = p_keep where user_id = p_drop;
    update identity.phone_changes set user_id = p_keep where user_id = p_drop;
    update identity.phone_auto_approvals set user_id = p_keep where user_id = p_drop;
    update install.technicians set user_id = p_keep where user_id = p_drop;
    update identity.deletion_requests set user_id = p_keep where user_id = p_drop;
    update tenancy.memberships set user_id = p_keep where user_id = p_drop;
    update billing.approval_votes set staff_id = p_keep where staff_id = p_drop;
    update alerts.notifications set user_id = p_keep where user_id = p_drop;

    -- Every remaining column that references identity.users, in catalogue order.
    update alerts.alerts set acknowledged_by = p_keep where acknowledged_by = p_drop;
    update alerts.alerts set resolved_by = p_keep where resolved_by = p_drop;
    update alerts.settings set rules_updated_by = p_keep where rules_updated_by = p_drop;
    update alerts.settings set updated_by = p_keep where updated_by = p_drop;
    update alerts.tenant_caps set updated_by = p_keep where updated_by = p_drop;
    update billing.approval_rules set set_by = p_keep where set_by = p_drop;
    update billing.approvals set requested_by = p_keep where requested_by = p_drop;
    update billing.credit_notes set created_by = p_keep where created_by = p_drop;
    update billing.package_terms set set_by = p_keep where set_by = p_drop;
    update billing.receipts set recorded_by = p_keep where recorded_by = p_drop;
    update billing.reconciliations set by_user = p_keep where by_user = p_drop;
    update billing.refunds set recorded_by = p_keep where recorded_by = p_drop;
    update billing.subscriptions set set_by = p_keep where set_by = p_drop;
    update billing.tenant_prices set set_by = p_keep where set_by = p_drop;
    update core.collection_shortcodes set added_by = p_keep where added_by = p_drop;
    update core.collection_shortcodes set advertise_approved_by = p_keep where advertise_approved_by = p_drop;
    update core.collection_shortcodes set advertise_asked_by = p_keep where advertise_asked_by = p_drop;
    update core.collection_shortcodes set retire_approved_by = p_keep where retire_approved_by = p_drop;
    update core.collection_shortcodes set retire_asked_by = p_keep where retire_asked_by = p_drop;
    update core.sms_wording_versions set updated_by = p_keep where updated_by = p_drop;
    update core.sms_wordings set updated_by = p_keep where updated_by = p_drop;
    update devices.commands set actor = p_keep where actor = p_drop;
    update fleet.named_stage_versions set changed_by = p_keep where changed_by = p_drop;
    update fleet.named_stages set created_by = p_keep where created_by = p_drop;
    update fleet.named_stages set updated_by = p_keep where updated_by = p_drop;
    update fleet.stage_catalogues set updated_by = p_keep where updated_by = p_drop;
    update fleet.stage_name_settings set updated_by = p_keep where updated_by = p_drop;
    update fleet.stage_suggestions set decided_by = p_keep where decided_by = p_drop;
    update fleet.stage_suggestions set suggested_by = p_keep where suggested_by = p_drop;
    update fleet.vehicle_devices set linked_by = p_keep where linked_by = p_drop;
    update fleet.vehicle_payment_targets set set_by = p_keep where set_by = p_drop;
    update fleet.zone_overrides set decided_by = p_keep where decided_by = p_drop;
    update fleet.zone_sets set created_by = p_keep where created_by = p_drop;
    update identity.deletion_requests set decided_by = p_keep where decided_by = p_drop;
    update identity.devices set user_id = p_keep where user_id = p_drop;
    update identity.phone_auto_approvals set set_by = p_keep where set_by = p_drop;
    update identity.sessions set user_id = p_keep where user_id = p_drop;
    update identity.staff_logins_pending set user_id = p_keep where user_id = p_drop;
    update identity.staff_password_links set issued_by = p_keep where issued_by = p_drop;
    update install.job_check_starts set by_user = p_keep where by_user = p_drop;
    update install.job_checks set by_user = p_keep where by_user = p_drop;
    update install.job_photos set by_user = p_keep where by_user = p_drop;
    update install.jobs set created_by = p_keep where created_by = p_drop;
    update install.requests set created_by = p_keep where created_by = p_drop;
    update payments.assignments set by_user = p_keep where by_user = p_drop;
    update payments.cash_handins set by_user = p_keep where by_user = p_drop;
    update tenancy.invites set accepted_by = p_keep where accepted_by = p_drop;
    update tenancy.invites set invited_by = p_keep where invited_by = p_drop;
    update tenancy.ownership_transfers set confirmed_by = p_keep where confirmed_by = p_drop;
    update tenancy.ownership_transfers set from_user = p_keep where from_user = p_drop;
    update tenancy.ownership_transfers set to_user = p_keep where to_user = p_drop;
    update tenancy.support_grants set granted_by = p_keep where granted_by = p_drop;
    update trips.engine_thresholds set created_by = p_keep where created_by = p_drop;
    update trips.noise_visibility set updated_by = p_keep where updated_by = p_drop;
    update trips.rules_adoptions set set_by = p_keep where set_by = p_drop;
    update trips.tenant_engine set updated_by = p_keep where updated_by = p_drop;

    insert into identity.user_roles(user_id, kind, role)
    select p_keep, ur.kind, ur.role from identity.user_roles ur where ur.user_id = p_drop
    on conflict (user_id, kind) do nothing;

    update identity.users set
        name = coalesce(name, v_drop.name),
        password_hash = coalesce(password_hash, v_drop.password_hash),
        totp_secret_enc = coalesce(totp_secret_enc, v_drop.totp_secret_enc),
        totp_last_counter = greatest(totp_last_counter, v_drop.totp_last_counter),
        staff_locked_until = greatest(staff_locked_until, v_drop.staff_locked_until),
        cooling_until = greatest(cooling_until, v_drop.cooling_until),
        trusted_from = greatest(trusted_from, v_drop.trusted_from),
        updated_at = now()
    where id = p_keep;

    delete from identity.users where id = p_drop;
    update identity.users set phone = v_phone, email = v_email, updated_at = now() where id = p_keep;
    perform identity.revoke_sessions_of(p_keep, null);
    perform audit.record(p_actor, null, 'identity.user_merged', jsonb_build_object(
        'keep', p_keep, 'dropped', p_drop,
        'kinds', (select array_agg(ur.kind order by ur.kind) from identity.user_roles ur where ur.user_id = p_keep)));
end $$;
