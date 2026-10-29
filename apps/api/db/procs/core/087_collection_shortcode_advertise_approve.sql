-- core.collection_shortcode_advertise_approve: a second staff member makes an asked paybill the advertised one, or
-- refuses the ask.
-- Callers: rada_api (staff with platform_settings, other than the one who asked).
-- Parameters: p_actor, p_shortcode, p_approve (true advertises it, false refuses and clears the ask), p_reason
-- (1..200 characters, for the audit), p_version (the row's version as read).
-- Raises: RD403 from identity.assert_staff, same_approver, permission_denied (the setup account never decides),
-- staff_untrusted (nor does an account in its first 72 hours, identity.staff_trusted);
-- RD404 shortcode_not_found; RD400 state_invalid, reason_invalid; RD409 version_conflict, advertise_not_asked,
-- shortcode_not_advertisable (retired, or a retirement asked since), shortcode_unproven.
-- Invariants: the asker never approves, here and by the table's check, so every billing SMS names a number two
-- people chose. Approving re-checks, under the lock core.collection_shortcode_set_advertised takes, what the ask
-- checked: a paybill in force, no retirement asked, and Safaricom's confirmation at the billing door. It then moves
-- the advertisement in one statement each way, so no SMS ever names two numbers or a withdrawn one. Approving an
-- advertised row again by its approver returns it. Audited: an approval as core.collection_shortcode_advertised,
-- the event a withdrawal also writes, and a refusal as its own event.
create or replace function core.collection_shortcode_advertise_approve(p_actor uuid, p_shortcode text,
                                                                       p_approve boolean, p_reason text,
                                                                       p_version integer)
returns core.collection_shortcode_t
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_row core.collection_shortcodes;
    v_was text;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_actor = identity.bootstrap_actor() then
        raise exception 'the setup account never decides' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if not identity.staff_trusted(p_actor, 'platform_settings') then
        raise exception 'a staff account takes part in a two-person rule 72 hours after it is created or reset'
            using errcode = 'RD403', hint = 'staff_untrusted';
    end if;
    if p_approve is null then
        raise exception 'approve must be true or false' using errcode = 'RD400', hint = 'state_invalid';
    end if;
    if p_reason is null or not billing.text_ok(btrim(p_reason), 200) then
        raise exception 'a reason of 1..200 chars is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    perform pg_advisory_xact_lock(hashtextextended('core.collection_shortcode:advertised', 0));
    select * into v_row from core.collection_shortcodes c where c.shortcode = p_shortcode for update;
    if v_row.shortcode is null then
        raise exception 'no such collection shortcode' using errcode = 'RD404', hint = 'shortcode_not_found';
    end if;
    if p_approve and v_row.advertised and v_row.advertise_approved_by = p_actor then
        return core.collection_shortcode_row(p_shortcode);
    end if;
    if v_row.advertised or v_row.advertise_asked_at is null then
        raise exception 'no ask to advertise is waiting' using errcode = 'RD409', hint = 'advertise_not_asked';
    end if;
    if v_row.advertise_asked_by = p_actor then
        raise exception 'the asker cannot decide the ask' using errcode = 'RD403', hint = 'same_approver';
    end if;
    if p_version is distinct from v_row.version then
        raise exception 'the shortcode changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    if p_approve then
        if v_row.kind <> 'paybill' or v_row.retired_at is not null or v_row.retire_asked_at is not null then
            raise exception 'only a paybill in force, with no retirement asked, may be advertised'
                using errcode = 'RD409', hint = 'shortcode_not_advertisable';
        end if;
        if not exists (select 1 from payments.payments p
                       where p.shortcode = p_shortcode and p.state = 'collection' and p.source = 'daraja_billing') then
            raise exception 'no confirmation from Safaricom has reached this paybill yet' using errcode = 'RD409',
                hint = 'shortcode_unproven';
        end if;
        update core.collection_shortcodes c
        set advertised = false, advertise_asked_by = null, advertise_asked_at = null, advertise_approved_by = null,
            advertised_at = null, version = c.version + 1
        where c.advertised and c.shortcode <> p_shortcode
        returning c.shortcode into v_was;
        update core.collection_shortcodes c
        set advertised = true, advertise_approved_by = p_actor, advertised_at = greatest(now(), c.advertise_asked_at),
            version = c.version + 1
        where c.shortcode = p_shortcode;
    else
        update core.collection_shortcodes c
        set advertise_asked_by = null, advertise_asked_at = null, version = c.version + 1
        where c.shortcode = p_shortcode;
    end if;
    perform audit.record(p_actor, null,
                         case when p_approve then 'core.collection_shortcode_advertised'
                              else 'core.collection_shortcode_advertise_refused' end,
                         jsonb_build_object('shortcode', p_shortcode, 'advertised', p_approve, 'withdrawn', v_was,
                                            'reason', btrim(p_reason), 'asked_by', v_row.advertise_asked_by,
                                            'asked_at', v_row.advertise_asked_at));
    return core.collection_shortcode_row(p_shortcode);
end $$;
