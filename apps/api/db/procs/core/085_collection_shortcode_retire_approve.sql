-- core.collection_shortcode_retire_approve: a second staff member retires an asked shortcode, or refuses the ask.
-- Callers: rada_api (staff with platform_settings, other than the one who asked).
-- Parameters: p_actor, p_shortcode, p_approve (true retires, false refuses and clears the ask), p_reason (1..200
-- characters, for the audit), p_version (the row's version as read).
-- Raises: RD403 from identity.assert_staff, same_approver, permission_denied (the setup account never decides),
-- staff_untrusted (nor does an account in its first 72 hours, identity.staff_trusted);
-- RD404 shortcode_not_found; RD400 state_invalid, reason_invalid; RD409 version_conflict, retire_not_asked,
-- shortcode_retired (refusing a retired one).
-- Invariants: the asker never approves (here and by the table's check), nor does the setup account, so the two are
-- always two people. Retiring clears any ask to advertise the number. Retiring stamps retired_at now: payments
-- whose trans_time is before it still route as collections, later ones do not, and the row is then fixed whole by
-- its trigger, so a retirement is never undone; a number that comes back is a new decision outside this
-- procedure. Approving an already retired row again returns it. Audited.
create or replace function core.collection_shortcode_retire_approve(p_actor uuid, p_shortcode text,
                                                                    p_approve boolean, p_reason text,
                                                                    p_version integer)
returns core.collection_shortcode_t
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_row core.collection_shortcodes;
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
    select * into v_row from core.collection_shortcodes c where c.shortcode = p_shortcode for update;
    if v_row.shortcode is null then
        raise exception 'no such collection shortcode' using errcode = 'RD404', hint = 'shortcode_not_found';
    end if;
    if v_row.retired_at is not null then
        if p_approve and v_row.retire_approved_by = p_actor then
            return core.collection_shortcode_row(p_shortcode);
        end if;
        raise exception 'the shortcode is retired' using errcode = 'RD409', hint = 'shortcode_retired';
    end if;
    if v_row.retire_asked_at is null then
        raise exception 'no retirement is asked' using errcode = 'RD409', hint = 'retire_not_asked';
    end if;
    if v_row.retire_asked_by = p_actor then
        raise exception 'the asker cannot decide the retirement' using errcode = 'RD403', hint = 'same_approver';
    end if;
    if p_version is distinct from v_row.version then
        raise exception 'the shortcode changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    if p_approve then
        update core.collection_shortcodes c
        set retire_approved_by = p_actor, retired_at = greatest(now(), c.retire_asked_at), advertise_asked_by = null,
            advertise_asked_at = null, version = c.version + 1
        where c.shortcode = p_shortcode;
    else
        update core.collection_shortcodes c
        set retire_asked_by = null, retire_asked_at = null, version = c.version + 1
        where c.shortcode = p_shortcode;
    end if;
    perform audit.record(p_actor, null,
                         case when p_approve then 'core.collection_shortcode_retired'
                              else 'core.collection_shortcode_retire_refused' end,
                         jsonb_build_object('shortcode', p_shortcode, 'reason', btrim(p_reason),
                                            'asked_by', v_row.retire_asked_by, 'asked_at', v_row.retire_asked_at));
    return core.collection_shortcode_row(p_shortcode);
end $$;
