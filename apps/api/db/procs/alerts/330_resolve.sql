-- alerts.resolve: a member closes an alert, with an optional note.
-- Callers: rada_api.
-- Parameters: p_actor (member with alerts_manage), p_tenant, p_alert, p_note (up to 200 characters).
-- Raises: RD403 from tenancy.assert_member, then feature_off; RD404 alert_not_found (what alerts.visible_alert
-- hides, money kinds included); RD400 note_invalid.
-- Invariants: open or acknowledged -> resolved, under the row lock, audited. Resolving a resolved alert returns it
-- unchanged, keeping the first note. A resolved alert is never reopened: raising its key again only counts an
-- occurrence.
create or replace function alerts.resolve(p_actor uuid, p_tenant uuid, p_alert uuid, p_note text default null)
returns alerts.alert_t
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_a alerts.alerts;
begin
    v_a := alerts.visible_alert(p_actor, p_tenant, p_alert, 'alerts_manage', true);
    if length(p_note) > 200 then
        raise exception 'note up to 200 characters' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    if v_a.status <> 'resolved' then
        update alerts.alerts a set status = 'resolved', resolved_at = now(), resolved_by = p_actor,
                                   resolution_note = nullif(p_note, '')
        where a.id = p_alert
        returning * into v_a;
        perform audit.record(p_actor, p_tenant, 'alerts.resolve',
                             jsonb_build_object('alert_id', p_alert, 'note', nullif(p_note, '')));
    end if;
    return alerts.alert_row(v_a);
end $$;
