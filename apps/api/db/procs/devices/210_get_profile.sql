-- devices.get_profile: the configuration profile for a tracker model.
-- Callers: rada_api, rada_worker.
-- Parameters: p_model.
-- Raises: RD404 profile_not_found.
-- Invariants: read-only; params is an object of parameter id to value strings.
create or replace function devices.get_profile(p_model text)
returns devices.profile_t
language plpgsql stable
security definer set search_path = pg_catalog, devices
as $$
declare
    v_out devices.profile_t;
begin
    select p.model, p.name, p.params, p.updated_at into v_out
    from devices.profiles p where p.model = p_model;
    if not found then
        raise exception 'unknown model %', p_model using errcode = 'RD404', hint = 'profile_not_found';
    end if;
    return v_out;
end $$;
