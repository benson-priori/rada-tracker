-- core.sms_wording_history: every text one SMS key has had, newest first, for the staff panel.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_key, p_before (a version: the page holds the versions below it; null for the newest),
-- p_limit (clamped to 1..200, 50 when null).
-- Raises: RD403 from identity.assert_staff; RD404 wording_not_found.
-- Invariants: the version in force is the first row of the first page, and the seed is version 1 with no
-- updated_by. The primary key (key, version) serves the page.
create or replace function core.sms_wording_history(p_actor uuid, p_key text, p_before integer default null,
                                                    p_limit integer default null)
returns table(version integer, text text, updated_at timestamptz, updated_by uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if not exists (select 1 from core.sms_wordings w where w.key = p_key) then
        raise exception 'no such SMS wording' using errcode = 'RD404', hint = 'wording_not_found';
    end if;
    return query
        select v.version, v.body, v.updated_at, v.updated_by
        from core.sms_wording_versions v
        where v.key = p_key and (p_before is null or v.version < p_before)
        order by v.version desc
        limit least(greatest(coalesce(p_limit, 50), 1), 200);
end $$;
