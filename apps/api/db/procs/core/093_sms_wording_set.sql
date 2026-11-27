-- core.sms_wording_set: staff change the text of one SMS key; the staff panel's revert writes the seed held in code
-- through here too.
-- Callers: rada_api (staff with platform_settings, after the route has run rada.adapters.sms.wording.validate).
-- Parameters: p_actor, p_key, p_text (the new text, placeholders as {name}), p_version (the version as read).
-- Raises: RD403 from identity.assert_staff, staff_untrusted (a guarded key, by an account in its first 72 hours or
-- the setup account: identity.staff_trusted); RD400 text_invalid (null, empty or over 1000 characters),
-- placeholders_changed (the {name} set differs from the text in force, or a brace is left outside a placeholder);
-- RD404 wording_not_found; RD409 stale_version.
-- Invariants:
--  1. The content rules (GSM-7, segments, the opening, fixed clauses, links and phone numbers) are the route's,
--     through validate; here only what a sender needs to render at all is held: the same placeholders.
--  2. The text in force asked again returns the row and writes nothing, whatever the version, so a retried save
--     is safe.
--  3. Every version is kept in core.sms_wording_versions and audited as core.sms_wording_set with the old and the
--     new text.
--  4. A change to a guarded key (the codes, the invite, the old-number notice, the billing messages with the
--     payment instruction) raises the security alert sms_wording_changed, high, naming in notify every other
--     active staff member holding platform_settings and every active super, because a changed text there is how a
--     phishing message or a redirected payment would be planted.
create or replace function core.sms_wording_set(p_actor uuid, p_key text, p_text text, p_version integer)
returns core.sms_wording_t
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_row core.sms_wordings;
    v_now timestamptz := now();
    v_notify jsonb;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_text is null or length(p_text) not between 1 and 1000 then
        raise exception 'text must be 1..1000 characters' using errcode = 'RD400', hint = 'text_invalid';
    end if;
    select * into v_row from core.sms_wordings w where w.key = p_key for update;
    if v_row.key is null then
        raise exception 'no such SMS wording' using errcode = 'RD404', hint = 'wording_not_found';
    end if;
    if p_text = v_row.body then
        return (v_row.key, v_row.body, v_row.version, v_row.guarded, v_row.updated_at,
                v_row.updated_by)::core.sms_wording_t;
    end if;
    if v_row.guarded and not identity.staff_trusted(p_actor, 'platform_settings') then
        raise exception 'a staff account changes a guarded SMS 72 hours after it is created or reset'
            using errcode = 'RD403', hint = 'staff_untrusted';
    end if;
    if p_version is distinct from v_row.version then
        raise exception 'the wording changed since it was read' using errcode = 'RD409', hint = 'stale_version';
    end if;
    if regexp_replace(p_text, '\{[a-z][a-z0-9_]*\}', '', 'g') ~ '[{}]'
       or array(select distinct m[1] from regexp_matches(p_text, '\{([a-z][a-z0-9_]*)\}', 'g') m order by 1)
          is distinct from
          array(select distinct m[1] from regexp_matches(v_row.body, '\{([a-z][a-z0-9_]*)\}', 'g') m order by 1) then
        raise exception 'the placeholders must stay as they are' using errcode = 'RD400', hint = 'placeholders_changed';
    end if;

    update core.sms_wordings w
    set body = p_text, version = w.version + 1, updated_by = p_actor, updated_at = v_now
    where w.key = p_key;
    insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
    values (p_key, v_row.version + 1, p_text, p_actor, v_now);
    perform audit.record(p_actor, null, 'core.sms_wording_set', jsonb_build_object(
        'key', p_key, 'guarded', v_row.guarded, 'version', v_row.version + 1, 'was', v_row.version,
        'old', v_row.body, 'new', p_text));

    if v_row.guarded then
        select coalesce(jsonb_agg(u.id order by u.id), '[]'::jsonb) into v_notify
        from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff'
        where u.status = 'active' and u.id <> p_actor
          and (r.role = 'super'
               or exists (select 1 from identity.permission_matrix pm
                          where pm.kind = 'staff' and pm.role = r.role and pm.perm = 'platform_settings'));
        perform core.security_alert('sms_wording_changed', 'high', p_key, jsonb_build_object(
            'actor', p_actor, 'key', p_key, 'version', v_row.version + 1, 'old', v_row.body, 'new', p_text,
            'notify', v_notify));
    end if;
    return (p_key, p_text, v_row.version + 1, v_row.guarded, v_now, p_actor)::core.sms_wording_t;
end $$;
