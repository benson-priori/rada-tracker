-- devices.set_profile: create or replace the configuration profile for a tracker model.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_edit), p_model (3..16 upper-case letters or digits), p_name (1..60),
-- p_params (object whose keys are digit parameter ids and whose values are strings).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 profile_invalid.
-- Invariants: the shape is validated before storage so commissioning never meets a malformed profile; audited.
create or replace function devices.set_profile(p_actor uuid, p_model text, p_name text, p_params jsonb)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform identity.assert_staff(p_actor, 'inventory_edit');
    if p_model is null or p_model !~ '^[A-Z0-9]{3,16}$'
       or p_name is null or length(p_name) not between 1 and 60
       or p_params is null or jsonb_typeof(p_params) <> 'object'
       or exists (select 1 from jsonb_each(p_params) e
                  where e.key !~ '^[0-9]{1,6}$' or jsonb_typeof(e.value) <> 'string') then
        raise exception 'profile must be a model, a name and an object of digit keys to string values'
            using errcode = 'RD400', hint = 'profile_invalid';
    end if;
    insert into devices.profiles(model, name, params) values (p_model, p_name, p_params)
    on conflict (model) do update set name = excluded.name, params = excluded.params, updated_at = now();
    perform audit.record(p_actor, null, 'devices.profile_set',
        jsonb_build_object('model', p_model, 'name', p_name, 'params', p_params));
end $$;
