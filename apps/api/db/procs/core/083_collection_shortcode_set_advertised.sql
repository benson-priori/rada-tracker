-- core.collection_shortcode_set_advertised: ask for a paybill to become the one billing SMS tell tenants to pay into,
-- or withdraw (the advertisement, or your own ask).
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_shortcode, p_advertised (true asks; false withdraws the advertisement, so no SMS names a
-- paybill until another is approved, or withdraws the ask if p_actor made it), p_version (the row's version as read).
-- Raises: RD403 from identity.assert_staff, permission_denied (the setup account asks nothing), staff_untrusted (an
-- account in its first 72 hours asks nothing, identity.staff_trusted); RD404
-- shortcode_not_found; RD400 state_invalid (null p_advertised); RD409 version_conflict, shortcode_not_advertisable
-- (a till, retired, or with a retirement asked), shortcode_unproven (no confirmation from Safaricom has reached it
-- yet), advertise_asked (someone else's ask is waiting; they withdraw it or another person refuses it).
-- Invariants: asking advertises nothing. Only core.collection_shortcode_advertise_approve, by another staff member,
-- moves the advertisement, because every billing SMS names that number. A paybill is asked for only once Safaricom
-- has delivered a confirmation for it to Rada's billing door (a daraja_billing collection, origin-checked and behind
-- the billing door's path secret), so a number Rada does not hold is refused before anyone approves it. A manual entry
-- is staff-typed and a fare-door confirmation comes through a URL registered for every tenant's numbers, so neither
-- proves anything. Withdrawing the advertisement is one person's act and is never harmful. The present state asked
-- again (an ask by its asker, a withdrawal of nothing) returns the row and writes nothing, whatever the version.
-- Audited: withdrawing the advertisement as core.collection_shortcode_advertised, like an approval, and the asks as
-- their own events.
create or replace function core.collection_shortcode_set_advertised(p_actor uuid, p_shortcode text,
                                                                    p_advertised boolean, p_version integer)
returns core.collection_shortcode_t
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_row core.collection_shortcodes;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_advertised is null then
        raise exception 'advertised must be true or false' using errcode = 'RD400', hint = 'state_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    perform pg_advisory_xact_lock(hashtextextended('core.collection_shortcode:advertised', 0));
    select * into v_row from core.collection_shortcodes c where c.shortcode = p_shortcode for update;
    if v_row.shortcode is null then
        raise exception 'no such collection shortcode' using errcode = 'RD404', hint = 'shortcode_not_found';
    end if;
    if (p_advertised and (v_row.advertised or v_row.advertise_asked_by = p_actor))
       or (not p_advertised and not v_row.advertised and v_row.advertise_asked_at is null) then
        return core.collection_shortcode_row(p_shortcode);
    end if;
    if p_advertised and p_actor = identity.bootstrap_actor() then
        raise exception 'the setup account never asks' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if p_advertised and not identity.staff_trusted(p_actor, 'platform_settings') then
        raise exception 'a staff account takes part in a two-person rule 72 hours after it is created or reset'
            using errcode = 'RD403', hint = 'staff_untrusted';
    end if;
    if p_version is distinct from v_row.version then
        raise exception 'the shortcode changed since it was read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    if v_row.advertise_asked_at is not null and not v_row.advertised and v_row.advertise_asked_by <> p_actor then
        raise exception 'another staff member''s ask is waiting' using errcode = 'RD409', hint = 'advertise_asked';
    end if;
    if p_advertised then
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
        set advertise_asked_by = p_actor, advertise_asked_at = now(), version = c.version + 1
        where c.shortcode = p_shortcode;
        perform audit.record(p_actor, null, 'core.collection_shortcode_advertise_asked',
                             jsonb_build_object('shortcode', p_shortcode));
    elsif v_row.advertised then
        update core.collection_shortcodes c
        set advertised = false, advertise_asked_by = null, advertise_asked_at = null, advertise_approved_by = null,
            advertised_at = null, version = c.version + 1
        where c.shortcode = p_shortcode;
        perform audit.record(p_actor, null, 'core.collection_shortcode_advertised',
                             jsonb_build_object('shortcode', p_shortcode, 'advertised', false,
                                                'asked_by', v_row.advertise_asked_by,
                                                'approved_by', v_row.advertise_approved_by));
    else
        update core.collection_shortcodes c
        set advertise_asked_by = null, advertise_asked_at = null, version = c.version + 1
        where c.shortcode = p_shortcode;
        perform audit.record(p_actor, null, 'core.collection_shortcode_advertise_withdrawn',
                             jsonb_build_object('shortcode', p_shortcode));
    end if;
    return core.collection_shortcode_row(p_shortcode);
end $$;
