-- trips.excursions_apply: write one call's excursions for a vehicle.
-- Callers: procedures only (trips.engine_apply, trips.history_apply, trips.rerun_apply), so the three writers keep
-- the same excursions. Not granted.
-- Parameters: p_vehicle, p_tenant (the vehicle's), p_engine_version, p_excursions (an array of at most p_max objects
-- {zone: the terminus left, 1..60 characters; exited_at; returned_at: after exited_at, or null for one that never
-- came back; distance_m: a whole number of metres, 0 or more; kind: what kind of noise the run was, one of loop,
-- garage, car_wash, fuel and positioning, absent means loop; loops: how many loops it made, 1..500, absent means
-- 1}), p_max.
-- Raises: RD400 excursions_invalid (not an array, too many, an object of the wrong shape, an unknown kind, or two
-- with one exit time).
-- Invariants: upserted on (vehicle_id, exited_at), so a re-sent or rebuilt excursion replaces the stored one; the row
-- is updated only when it changed. The table's checks (migration 0056) hold the same rules; they are raised here as
-- excursions_invalid so the worker gets a hint, not a constraint name. The callers bound the times.
-- Returns the excursions written, the earliest exit and the latest end (the return, else the exit), for the callers'
-- window checks.
create or replace function trips.excursions_apply(p_vehicle uuid, p_tenant uuid, p_engine_version integer,
                                                  p_excursions jsonb, p_max integer)
returns table(written integer, first_exit timestamptz, last_end timestamptz)
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_x jsonb := coalesce(p_excursions, '[]'::jsonb);
begin
    if jsonb_typeof(v_x) <> 'array' or jsonb_array_length(v_x) > p_max
       or exists (select 1 from jsonb_array_elements(v_x) x
                  where jsonb_typeof(x) <> 'object'
                     or jsonb_typeof(x -> 'zone') is distinct from 'string'
                     or jsonb_typeof(x -> 'exited_at') is distinct from 'string'
                     or jsonb_typeof(x -> 'returned_at') not in ('string', 'null')
                     or jsonb_typeof(x -> 'distance_m') is distinct from 'number'
                     or (x ? 'kind' and (x ->> 'kind') not in ('loop', 'garage', 'car_wash', 'fuel', 'positioning'))
                     or (x ? 'loops' and jsonb_typeof(x -> 'loops') is distinct from 'number')) then
        raise exception 'excursions is an array of at most % objects with a zone, an exit, a distance, '
                        'a kind of loop, garage, car_wash, fuel or positioning and a loop count', p_max
            using errcode = 'RD400', hint = 'excursions_invalid';
    end if;
    begin
        insert into trips.excursions as e(vehicle_id, tenant_id, zone, exited_at, returned_at, distance_m,
                                          engine_version, kind, loops)
        select p_vehicle, p_tenant, left(x ->> 'zone', 60), (x ->> 'exited_at')::timestamptz,
               (x ->> 'returned_at')::timestamptz, (x ->> 'distance_m')::integer, coalesce(p_engine_version, 1),
               coalesce(x ->> 'kind', 'loop'), coalesce((x ->> 'loops')::numeric::integer, 1)
        from jsonb_array_elements(v_x) x
        on conflict (vehicle_id, exited_at) do update
            set zone = excluded.zone, returned_at = excluded.returned_at, distance_m = excluded.distance_m,
                engine_version = excluded.engine_version, kind = excluded.kind, loops = excluded.loops,
                updated_at = now()
            where (e.zone, e.returned_at, e.distance_m, e.engine_version, e.kind, e.loops)
                  is distinct from (excluded.zone, excluded.returned_at, excluded.distance_m,
                                    excluded.engine_version, excluded.kind, excluded.loops);
    exception when invalid_datetime_format or datetime_field_overflow or invalid_text_representation
                   or numeric_value_out_of_range or check_violation or not_null_violation or cardinality_violation then
        raise exception 'each excursion has a zone, an exit before its return, a whole distance, a loop count of '
                        '1 to 500, and one exit time'
            using errcode = 'RD400', hint = 'excursions_invalid';
    end;
    return query
        select jsonb_array_length(v_x), min((x ->> 'exited_at')::timestamptz),
               max(coalesce((x ->> 'returned_at')::timestamptz, (x ->> 'exited_at')::timestamptz))
        from jsonb_array_elements(v_x) x;
end $$;
