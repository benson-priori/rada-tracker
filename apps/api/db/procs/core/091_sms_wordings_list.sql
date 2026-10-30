-- core.sms_wordings_list: every SMS wording in force, for the staff panel.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor.
-- Raises: RD403 from identity.assert_staff.
-- Invariants: one row per key, by key; the catalogue is a few dozen keys at most, so the list is not paged.
create or replace function core.sms_wordings_list(p_actor uuid)
returns setof core.sms_wording_t
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    return query
        select w.key, w.body, w.version, w.guarded, w.updated_at, w.updated_by
        from core.sms_wordings w
        order by w.key;
end $$;
