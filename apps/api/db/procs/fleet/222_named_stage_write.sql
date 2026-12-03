-- fleet.named_stage_create: staff add a stage with the name passengers use, collected from customers, drivers or
-- conductors, or a catalogue stop's name confirmed as the one passengers say.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue); p_name (1 to 60); p_aliases (up to 10 other names); p_lat, p_lon;
-- p_radius_m (20 to 500, null for the staff-set default); p_source (customer or catalogue); p_catalogue and
-- p_stop_id (the catalogue stop it sits on, both or neither); p_reason (1 to 300: who said it, required).
-- Raises: RD403 from identity.assert_staff; RD400 name_invalid, aliases_invalid, note_invalid, place_invalid,
-- source_invalid, stop_unknown; RD409 stage_exists.
-- Invariants: written as version 1 with its version row and an audit row. A retry with the same arguments after a
-- lost connection finds the stage it made (same name, place and radius) and returns it unchanged; anything else of
-- that name at that place is RD409 stage_exists. Approved owner suggestions take source owner through
-- fleet.stage_suggestion_approve, never here.
create or replace function fleet.named_stage_create(p_actor uuid, p_name text, p_aliases text[], p_lat double precision,
                                                    p_lon double precision, p_radius_m integer, p_source text,
                                                    p_catalogue text, p_stop_id text, p_reason text)
returns fleet.named_stage_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_name text;
    v_aliases text[];
    v_reason text;
    v_radius integer;
    v_s fleet.named_stages;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    v_name := fleet.stage_text(p_name, 60, 'name_invalid');
    if v_name is null then
        raise exception 'a stage name is required' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    v_aliases := fleet.named_stage_aliases(v_name, p_aliases);
    v_reason := fleet.stage_text(p_reason, 300, 'note_invalid');
    if v_reason is null then
        raise exception 'say who gave the name' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    v_radius := coalesce(p_radius_m, (fleet.named_stage_settings()).radius_default_m);
    if p_lat is null or p_lon is null or p_lat not between -90 and 90 or p_lon not between -180 and 180
       or p_lat = 0 and p_lon = 0 or v_radius not between 20 and 500 then
        raise exception 'a place is a point and a radius of 20 to 500 m' using errcode = 'RD400', hint = 'place_invalid';
    end if;
    if p_source is null or p_source not in ('customer', 'catalogue') then
        raise exception 'the source is customer or catalogue' using errcode = 'RD400', hint = 'source_invalid';
    end if;
    if (p_catalogue is null) <> (p_stop_id is null)
       or p_catalogue is not null
          and not exists (select 1 from fleet.stage_stops t where t.catalogue = p_catalogue and t.stop_id = p_stop_id) then
        raise exception 'no such catalogue stop' using errcode = 'RD400', hint = 'stop_unknown';
    end if;

    perform fleet.named_stages_lock();
    select * into v_s from fleet.named_stages s
    where s.status = 'active' and s.name = v_name and s.aliases = v_aliases and s.lat = p_lat and s.lon = p_lon
      and s.radius_m = v_radius and s.created_by = p_actor and s.version = 1;
    if v_s.id is not null then
        return fleet.named_stage_row(v_s);
    end if;
    perform fleet.named_stage_clash(null, v_name, p_lat, p_lon, v_radius);
    insert into fleet.named_stages(name, aliases, lat, lon, radius_m, source, catalogue, stop_id, created_by,
                                   updated_by)
    values (v_name, v_aliases, p_lat, p_lon, v_radius, p_source, p_catalogue, p_stop_id, p_actor, p_actor)
    returning * into v_s;
    perform fleet.named_stage_record(v_s, 'created', v_reason, null);
    return fleet.named_stage_row(v_s);
end $$;

-- fleet.visible_named_stage: lock a named stage for a staff change.
-- Callers: procedures only, after identity.assert_staff.
-- Raises: RD404 stage_not_found.
create or replace function fleet.visible_named_stage(p_stage uuid)
returns fleet.named_stages
language plpgsql volatile
set search_path = pg_catalog, fleet
as $$
declare
    v_s fleet.named_stages;
begin
    select * into v_s from fleet.named_stages s where s.id = p_stage for update;
    if v_s.id is null then
        raise exception 'no such stage' using errcode = 'RD404', hint = 'stage_not_found';
    end if;
    return v_s;
end $$;

-- fleet.named_stage_update: staff correct a stage: its name, other names, place and radius, all given.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_stage, p_version (the version the change was made against),
-- p_name, p_aliases, p_lat, p_lon, p_radius_m (20 to 500), p_reason (1 to 300, required).
-- Raises: RD403 from identity.assert_staff; RD404 stage_not_found; RD400 name_invalid, aliases_invalid,
-- note_invalid, place_invalid; RD409 stage_retired, version_conflict, stage_exists.
-- Invariants: a full replace: nothing given is kept from the old row except the source and catalogue stop. The same
-- values again change nothing, write no version and are not audited, whatever p_version says, so a retry after a
-- lost connection is safe; different values against an older version are RD409 version_conflict and never
-- overwrite. A retired stage is restored first (named_stage_set_status). Each change is a new version.
create or replace function fleet.named_stage_update(p_actor uuid, p_stage uuid, p_version integer, p_name text,
                                                    p_aliases text[], p_lat double precision, p_lon double precision,
                                                    p_radius_m integer, p_reason text)
returns fleet.named_stage_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_name text;
    v_aliases text[];
    v_reason text;
    v_s fleet.named_stages;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    perform fleet.named_stages_lock();
    v_s := fleet.visible_named_stage(p_stage);
    v_name := fleet.stage_text(p_name, 60, 'name_invalid');
    if v_name is null then
        raise exception 'a stage name is required' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    v_aliases := fleet.named_stage_aliases(v_name, p_aliases);
    v_reason := fleet.stage_text(p_reason, 300, 'note_invalid');
    if v_reason is null then
        raise exception 'say why the stage changed' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    if p_lat is null or p_lon is null or p_lat not between -90 and 90 or p_lon not between -180 and 180
       or p_lat = 0 and p_lon = 0 or p_radius_m is null or p_radius_m not between 20 and 500 then
        raise exception 'a place is a point and a radius of 20 to 500 m' using errcode = 'RD400', hint = 'place_invalid';
    end if;
    if v_s.name = v_name and v_s.aliases = v_aliases and v_s.lat = p_lat and v_s.lon = p_lon
       and v_s.radius_m = p_radius_m then
        return fleet.named_stage_row(v_s);
    end if;
    if v_s.status <> 'active' then
        raise exception 'restore the stage before changing it' using errcode = 'RD409', hint = 'stage_retired';
    end if;
    if p_version is distinct from v_s.version then
        raise exception 'the stage changed since it was read; read it again' using errcode = 'RD409',
            hint = 'version_conflict';
    end if;
    perform fleet.named_stage_clash(v_s.id, v_name, p_lat, p_lon, p_radius_m);
    update fleet.named_stages s
    set name = v_name, aliases = v_aliases, lat = p_lat, lon = p_lon, radius_m = p_radius_m,
        version = s.version + 1, updated_by = p_actor, updated_at = now()
    where s.id = v_s.id
    returning * into v_s;
    perform fleet.named_stage_record(v_s, 'edited', v_reason, null);
    return fleet.named_stage_row(v_s);
end $$;

-- fleet.named_stage_set_status: staff retire a stage, or restore a retired one.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_stage, p_version, p_status (active or retired), p_reason (1 to
-- 300, required).
-- Raises: RD403 from identity.assert_staff; RD404 stage_not_found; RD400 status_invalid, note_invalid; RD409
-- version_conflict, stage_exists (restoring beside an active stage of the same name).
-- Invariants: a retired stage names nothing from the next automatic zone run on, and is kept with its history, so a
-- retirement is undone by a restore. The status it already has changes nothing and is not audited.
create or replace function fleet.named_stage_set_status(p_actor uuid, p_stage uuid, p_version integer, p_status text,
                                                        p_reason text)
returns fleet.named_stage_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_reason text;
    v_s fleet.named_stages;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    if p_status is null or p_status not in ('active', 'retired') then
        raise exception 'the status is active or retired' using errcode = 'RD400', hint = 'status_invalid';
    end if;
    v_reason := fleet.stage_text(p_reason, 300, 'note_invalid');
    if v_reason is null then
        raise exception 'say why' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    perform fleet.named_stages_lock();
    v_s := fleet.visible_named_stage(p_stage);
    if v_s.status = p_status then
        return fleet.named_stage_row(v_s);
    end if;
    if p_version is distinct from v_s.version then
        raise exception 'the stage changed since it was read; read it again' using errcode = 'RD409',
            hint = 'version_conflict';
    end if;
    if p_status = 'active' then
        perform fleet.named_stage_clash(v_s.id, v_s.name, v_s.lat, v_s.lon, v_s.radius_m);
    end if;
    update fleet.named_stages s
    set status = p_status, version = s.version + 1, updated_by = p_actor, updated_at = now()
    where s.id = v_s.id
    returning * into v_s;
    perform fleet.named_stage_record(v_s, case p_status when 'active' then 'restored' else 'retired' end, v_reason,
                                     null);
    return fleet.named_stage_row(v_s);
end $$;
