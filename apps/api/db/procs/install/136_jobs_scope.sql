-- install.jobs_scope: which jobs an actor may list: authorises them and returns the checked filter (internal).
-- Callers: install.jobs_list and install.jobs_count, before they read a job.
-- Parameters: p_actor, p_filter: status, technician_id, from, to, q (up to 16 characters), limit, offset.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD400 filter_invalid.
-- Invariants: a technician reaches only their own jobs whatever the filter says, which is why technician_id is
-- overridden rather than validated, and why this one function does it for the list and for the count. Staff need
-- technicians_view. Opens RLS for the transaction, because a job's reader is not one tenant.
create or replace function install.jobs_scope(p_actor uuid, p_filter jsonb)
returns jsonb
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_kind text;
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    v_kind := identity.actor_kind(p_actor);
    if jsonb_typeof(v_f) <> 'object'
       or exists (select 1 from jsonb_object_keys(v_f) k
                  where k not in ('status', 'technician_id', 'from', 'to', 'q', 'limit', 'offset'))
       or (v_f ? 'q' and (jsonb_typeof(v_f -> 'q') <> 'string' or length(v_f ->> 'q') > 16)) then
        raise exception 'filter keys: status, technician_id, from, to, q, limit, offset'
            using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    begin
        perform (v_f ->> 'technician_id')::uuid, (v_f ->> 'from')::timestamptz, (v_f ->> 'to')::timestamptz,
                (v_f ->> 'limit')::integer;
    exception when others then
        raise exception 'bad filter value' using errcode = 'RD400', hint = 'filter_invalid';
    end;
    perform core.page_offset(v_f);
    if v_kind = 'technician' then
        v_f := jsonb_set(v_f, '{technician_id}', to_jsonb(p_actor::text));
    elsif v_kind = 'staff' then
        perform identity.assert_staff(p_actor, 'technicians_view');
    else
        raise exception 'technicians and staff only' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);

    return v_f;
end $$;
