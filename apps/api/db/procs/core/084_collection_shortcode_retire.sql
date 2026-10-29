-- core.collection_shortcode_retire: ask for one of Rada's shortcodes to stop being billing's, or withdraw the ask.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_shortcode, p_ask (true asks, false withdraws), p_reason (1..200 characters, for the
-- audit), p_version (the row's version as read).
-- Raises: RD403 from identity.assert_staff, permission_denied (the setup account asks nothing), staff_untrusted (an
-- account in its first 72 hours asks nothing, identity.staff_trusted); RD404
-- shortcode_not_found; RD400 state_invalid, reason_invalid; RD409 version_conflict, shortcode_retired,
-- shortcode_advertised (advertise another paybill first), retire_asked (someone else has asked).
-- Invariants: asking changes no routing; only core.collection_shortcode_retire_approve, by another staff member,
-- retires, because a wrong retirement sends Rada's money down the fare path. The advertised paybill cannot be asked
-- for, so a billing SMS always names one in force. Anyone with the right may withdraw, which is never harmful. The
-- present state asked again (by the same asker) returns the row and writes nothing. Audited.
create or replace function core.collection_shortcode_retire(p_actor uuid, p_shortcode text, p_ask boolean,
                                                            p_reason text, p_version integer)
returns core.collection_shortcode_t
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_row core.collection_shortcodes;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_ask is null then
        raise exception 'ask must be true or false' using errcode = 'RD400', hint = 'state_invalid';
    end if;
    if p_reason is null or not billing.text_ok(btrim(p_reason), 200) then
        raise exception 'a reason of 1..200 chars is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select * into v_row from core.collection_shortcodes c where c.shortcode = p_shortcode for update;
    if v_row.shortcode is null then
        raise exception 'no such collection shortcode' using errcode = 'RD404', hint = 'shortcode_not_found';
    end if;
    if v_row.retired_at is not null then
        raise exception 'the shortcode is retired' using errcode = 'RD409', hint = 'shortcode_retired';
    end if;
    if (p_ask and v_row.retire_asked_by = p_actor) or (not p_ask and v_row.retire_asked_at is null) then
        return core.collection_shortcode_row(p_shortcode);
    end if;
    if p_ask and p_actor = identity.bootstrap_actor() then
        raise exception 'the setup account never asks' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if p_ask and not identity.staff_trusted(p_actor, 'platform_settings') then
        raise exception 'a staff account takes part in a two-person rule 72 hours after it is created or reset'
            using errcode = 'RD403', hint = 'staff_untrusted';
    end if;
    if p_version is distinct from v_row.version then
        raise exception 'the shortcode changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    if p_ask and v_row.retire_asked_at is not null then
        raise exception 'a retirement is already asked' using errcode = 'RD409', hint = 'retire_asked';
    end if;
    if p_ask and v_row.advertised then
        raise exception 'advertise another paybill before retiring this one' using errcode = 'RD409',
            hint = 'shortcode_advertised';
    end if;
    update core.collection_shortcodes c
    set retire_asked_by = case when p_ask then p_actor end,
        retire_asked_at = case when p_ask then now() end,
        version = c.version + 1
    where c.shortcode = p_shortcode;
    perform audit.record(p_actor, null,
                         case when p_ask then 'core.collection_shortcode_retire_asked'
                              else 'core.collection_shortcode_retire_withdrawn' end,
                         jsonb_build_object('shortcode', p_shortcode, 'reason', btrim(p_reason),
                                            'asked_by', v_row.retire_asked_by));
    return core.collection_shortcode_row(p_shortcode);
end $$;
