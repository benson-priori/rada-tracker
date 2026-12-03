-- fleet.suggestable_zone: a zone of the fleet's newest published set that the actor may suggest a name for, after
-- asserting the membership and permission, leaving the tenant RLS context for the calling procedure.
-- Callers: procedures only (stage_suggest, stage_candidates).
-- Parameters: p_actor, p_tenant, p_zone.
-- Raises: RD403 from tenancy.assert_member (zones_edit); RD404 zone_not_found.
-- Invariants: the newest published set is the list of places the fleet's vehicles use; a draft zone, an older
-- version's zone, another fleet's zone and no zone get the same answer. Naming a place is a fleet-wide act, like
-- editing zones, so a member with a vehicle scope gets zone_not_found too.
create or replace function fleet.suggestable_zone(p_actor uuid, p_tenant uuid, p_zone uuid)
returns fleet.zones
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_z fleet.zones;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    if v_m.vehicle_scope is null then
        select z.* into v_z
        from fleet.zones z
        where z.id = p_zone
          and z.zone_set_id = (select s.id from fleet.zone_sets s
                               where s.tenant_id = p_tenant and s.status = 'published'
                               order by s.version desc limit 1);
    end if;
    if v_z.id is null then
        raise exception 'no such zone in the published set' using errcode = 'RD404', hint = 'zone_not_found';
    end if;
    return v_z;
end $$;

-- fleet.stage_candidates: the names already known near one of the fleet's zones, for the suggest form.
-- Callers: rada_api.
-- Parameters: p_actor (unscoped member with zones_edit), p_tenant, p_zone (a zone of the newest published set).
-- Raises: as fleet.suggestable_zone.
-- Invariants: within the staff-set candidate distance of the zone's centre; approved stages first, then catalogue
-- stops, nearest first (fleet.stage_candidates_near). Only approved names: no fleet's open suggestion is shown.
create or replace function fleet.stage_candidates(p_actor uuid, p_tenant uuid, p_zone uuid)
returns table(kind text, stage_id uuid, catalogue text, stop_id text, name text, aliases text[], lat double precision,
              lon double precision, distance_m integer, covers boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_z fleet.zones;
begin
    v_z := fleet.suggestable_zone(p_actor, p_tenant, p_zone);
    return query
        select * from fleet.stage_candidates_near(v_z.lat, v_z.lon, (fleet.named_stage_settings()).candidates_within_m);
end $$;

-- fleet.stage_suggest: an owner or manager suggests the name passengers use for one of the fleet's places.
-- Callers: rada_api.
-- Parameters: p_actor (unscoped member with zones_edit), p_tenant, p_zone (a zone of the newest published set),
-- p_name (1 to 60), p_note (at most 300: where it is, which route or direction; null for none).
-- Raises: RD403 from tenancy.assert_member; RD404 zone_not_found; RD400 name_invalid, note_invalid; RD409
-- suggestion_open (the fleet already has an open suggestion for this place), suggestions_full (50 open).
-- Invariants: the suggestion keeps the zone's name and centre as they were. Nobody outside the fleet sees it until
-- staff approve it, and approving is staff's alone (fleet.stage_suggestion_approve). One open suggestion per place
-- per fleet, a place being within 50 m of the zone's centre, so the queue is not filled with versions of one name;
-- the same name and note again is a retry and returns the open one. The fleet's suggestions take turns, so the
-- checks hold under concurrent requests. Audited in the fleet's own activity.
create or replace function fleet.stage_suggest(p_actor uuid, p_tenant uuid, p_zone uuid, p_name text, p_note text)
returns fleet.stage_suggestion_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_z fleet.zones;
    v_name text;
    v_note text;
    v_s fleet.stage_suggestions;
begin
    v_z := fleet.suggestable_zone(p_actor, p_tenant, p_zone);
    v_name := fleet.stage_text(p_name, 60, 'name_invalid');
    if v_name is null then
        raise exception 'a name is required' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    v_note := fleet.stage_text(p_note, 300, 'note_invalid');
    perform pg_advisory_xact_lock(hashtextextended('fleet.stage_suggest:' || p_tenant::text, 0));
    select * into v_s from fleet.stage_suggestions g
    where g.tenant_id = p_tenant and g.status = 'open'
      and (g.zone_id = v_z.id or fleet.distance_m(g.lat, g.lon, v_z.lat, v_z.lon) <= 50)
    order by g.suggested_at
    limit 1;
    if v_s.id is not null then
        if lower(v_s.name) = lower(v_name) and v_s.note is not distinct from v_note then
            return fleet.stage_suggestion_row(v_s);
        end if;
        raise exception 'this place already has an open suggestion; withdraw it first' using errcode = 'RD409',
            hint = 'suggestion_open';
    end if;
    if (select count(*) from fleet.stage_suggestions g where g.tenant_id = p_tenant and g.status = 'open') >= 50 then
        raise exception 'the fleet has 50 open suggestions; wait for staff to decide some' using errcode = 'RD409',
            hint = 'suggestions_full';
    end if;
    insert into fleet.stage_suggestions(tenant_id, zone_id, zone_name, lat, lon, name, note, suggested_by)
    values (p_tenant, v_z.id, v_z.name, v_z.lat, v_z.lon, v_name, v_note, p_actor)
    returning * into v_s;
    perform audit.record(p_actor, p_tenant, 'fleet.stage_suggested',
                         jsonb_build_object('suggestion_id', v_s.id, 'zone_id', v_z.id, 'name', v_name));
    return fleet.stage_suggestion_row(v_s);
end $$;

-- fleet.stage_suggestion_withdraw: the fleet takes back an open suggestion.
-- Callers: rada_api.
-- Parameters: p_actor (unscoped member with zones_edit), p_tenant, p_suggestion.
-- Raises: RD403 from tenancy.assert_member; RD404 suggestion_not_found; RD409 suggestion_state (already decided).
-- Invariants: kept as withdrawn, never deleted. Withdrawing again changes nothing and is not audited again. A scoped
-- member, another fleet's suggestion and no suggestion get the same answer.
create or replace function fleet.stage_suggestion_withdraw(p_actor uuid, p_tenant uuid, p_suggestion uuid)
returns fleet.stage_suggestion_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_s fleet.stage_suggestions;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    if v_m.vehicle_scope is null then
        select * into v_s from fleet.stage_suggestions g
        where g.id = p_suggestion and g.tenant_id = p_tenant for update;
    end if;
    if v_s.id is null then
        raise exception 'no such suggestion' using errcode = 'RD404', hint = 'suggestion_not_found';
    end if;
    if v_s.status = 'withdrawn' then
        return fleet.stage_suggestion_row(v_s);
    end if;
    if v_s.status <> 'open' then
        raise exception 'staff already decided this suggestion' using errcode = 'RD409', hint = 'suggestion_state';
    end if;
    update fleet.stage_suggestions g set status = 'withdrawn', decided_by = p_actor, decided_at = now()
    where g.id = v_s.id
    returning * into v_s;
    perform audit.record(p_actor, p_tenant, 'fleet.stage_suggestion_withdrawn',
                         jsonb_build_object('suggestion_id', v_s.id));
    return fleet.stage_suggestion_row(v_s);
end $$;

-- fleet.stage_suggestion_filter_check: refuse a suggestion filter the lists cannot honour.
-- Callers: procedures only.
-- Parameters: p_filter jsonb object with optional keys status (open, approved, rejected or withdrawn), limit (1 to
-- 200), offset.
-- Raises: RD400 filter_invalid.
create or replace function fleet.stage_suggestion_filter_check(p_filter jsonb)
returns void
language plpgsql immutable
set search_path = pg_catalog, fleet
as $$
begin
    if jsonb_typeof(p_filter) is distinct from 'object'
       or exists (select 1 from jsonb_object_keys(p_filter) k where k not in ('status', 'limit', 'offset'))
       or p_filter ? 'status'
          and coalesce(p_filter ->> 'status', '') not in ('open', 'approved', 'rejected', 'withdrawn')
       or p_filter ? 'limit' and not fleet.json_number_between(p_filter -> 'limit', 1, 200, true) then
        raise exception 'the filter takes status, limit and offset as documented'
            using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    perform core.page_offset(p_filter);
end $$;

-- fleet.stage_suggestions_list: one page of the fleet's own suggestions, newest first, with what staff decided.
-- Callers: rada_api.
-- Parameters: p_actor (member with zones_edit), p_tenant, p_filter (fleet.stage_suggestion_filter_check; limit
-- default 50).
-- Raises: RD403 from tenancy.assert_member; RD400 filter_invalid.
-- Invariants: a member with a vehicle scope gets an empty list; the id breaks ties so a page boundary holds.
-- Read-only.
create or replace function fleet.stage_suggestions_list(p_actor uuid, p_tenant uuid,
                                                        p_filter jsonb default '{}'::jsonb)
returns setof fleet.stage_suggestion_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    perform fleet.stage_suggestion_filter_check(v_f);
    if v_m.vehicle_scope is not null then
        return;
    end if;
    return query
        select r.*
        from fleet.stage_suggestions g
        cross join lateral fleet.stage_suggestion_row(g) r
        where g.tenant_id = p_tenant and (not v_f ? 'status' or g.status = v_f ->> 'status')
        order by g.suggested_at desc, g.id
        limit coalesce((v_f ->> 'limit')::integer, 50) offset core.page_offset(v_f);
end $$;

-- fleet.stage_suggestions_count: how many of the fleet's suggestions the filter reaches.
-- Callers: rada_api. Parameters and raises as fleet.stage_suggestions_list.
create or replace function fleet.stage_suggestions_count(p_actor uuid, p_tenant uuid,
                                                         p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    perform fleet.stage_suggestion_filter_check(v_f);
    if v_m.vehicle_scope is not null then
        return 0;
    end if;
    return (select count(*) from fleet.stage_suggestions g
            where g.tenant_id = p_tenant and (not v_f ? 'status' or g.status = v_f ->> 'status'));
end $$;

-- fleet.staff_stage_suggestions_list: one page of every fleet's suggestions for the office queue.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_filter (fleet.stage_suggestion_filter_check; status default
-- open; limit default 50).
-- Raises: RD403 from identity.assert_staff; RD400 filter_invalid.
-- Invariants: crosses fleets on purpose, gated on stage_catalogue. Open ones oldest first, so the queue is worked in
-- order; decided ones newest first. Paged in the database. Read-only.
create or replace function fleet.staff_stage_suggestions_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof fleet.stage_suggestion_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_status text;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    perform fleet.stage_suggestion_filter_check(v_f);
    v_status := coalesce(v_f ->> 'status', 'open');
    return query
        select r.*
        from fleet.stage_suggestions g
        cross join lateral fleet.stage_suggestion_row(g) r
        where g.status = v_status
        order by case when v_status = 'open' then g.suggested_at end,
                 case when v_status <> 'open' then g.suggested_at end desc, g.id
        limit coalesce((v_f ->> 'limit')::integer, 50) offset core.page_offset(v_f);
end $$;

-- fleet.staff_stage_suggestions_count: how many suggestions the office filter reaches.
-- Callers: rada_api (staff). Parameters and raises as fleet.staff_stage_suggestions_list.
create or replace function fleet.staff_stage_suggestions_count(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    perform fleet.stage_suggestion_filter_check(v_f);
    return (select count(*) from fleet.stage_suggestions g where g.status = coalesce(v_f ->> 'status', 'open'));
end $$;

-- fleet.staff_stage_suggestion_lock: lock a suggestion for a staff decision.
-- Callers: procedures only, after identity.assert_staff.
-- Raises: RD404 suggestion_not_found.
create or replace function fleet.staff_stage_suggestion_lock(p_suggestion uuid)
returns fleet.stage_suggestions
language plpgsql volatile
set search_path = pg_catalog, fleet
as $$
declare
    v_s fleet.stage_suggestions;
begin
    select * into v_s from fleet.stage_suggestions g where g.id = p_suggestion for update;
    if v_s.id is null then
        raise exception 'no such suggestion' using errcode = 'RD404', hint = 'suggestion_not_found';
    end if;
    return v_s;
end $$;

-- fleet.stage_suggestion_approve: staff approve a fleet's suggestion, as a new stage at its place or onto an
-- approved stage already there.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue); p_suggestion; p_stage (null for a new stage, else the stage the
-- name goes onto) and p_version (that stage's version, required with it); p_name (the stage's name as approved,
-- corrected if need be: the suggestion's own name, or the stage's name with the suggestion among the aliases);
-- p_aliases (the stage's other names, all of them); p_radius_m (20 to 500; null keeps an existing stage's radius
-- and gives a new one the staff-set default); p_note (at most 300, shown to the fleet; null for none).
-- Raises: RD403 from identity.assert_staff; RD404 suggestion_not_found, stage_not_found; RD400 name_invalid,
-- aliases_invalid, note_invalid, place_invalid; RD409 suggestion_state, stage_retired, version_conflict,
-- stage_exists.
-- Invariants: the stage is written at a new version with change approved and the suggestion's id, and the
-- suggestion is approved with the stage's id, in one transaction: a name is never public without the decision that
-- made it so. A new stage takes source owner and the suggestion's centre. Approving an approved suggestion onto the
-- same stage again is a retry and returns it unchanged. The audit row is the fleet's, so it shows in its activity.
create or replace function fleet.stage_suggestion_approve(p_actor uuid, p_suggestion uuid, p_stage uuid,
                                                          p_version integer, p_name text, p_aliases text[],
                                                          p_radius_m integer, p_note text)
returns fleet.stage_suggestion_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_g fleet.stage_suggestions;
    v_s fleet.named_stages;
    v_name text;
    v_aliases text[];
    v_note text;
    v_radius integer;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    perform fleet.named_stages_lock();
    v_g := fleet.staff_stage_suggestion_lock(p_suggestion);
    if v_g.status = 'approved' and (p_stage is null or v_g.stage_id = p_stage) then
        return fleet.stage_suggestion_row(v_g);
    end if;
    if v_g.status <> 'open' then
        raise exception 'this suggestion is already decided or withdrawn' using errcode = 'RD409',
            hint = 'suggestion_state';
    end if;
    v_name := fleet.stage_text(p_name, 60, 'name_invalid');
    if v_name is null then
        raise exception 'a stage name is required' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    v_aliases := fleet.named_stage_aliases(v_name, p_aliases);
    v_note := fleet.stage_text(p_note, 300, 'note_invalid');
    if p_radius_m is not null and p_radius_m not between 20 and 500 then
        raise exception 'a radius is 20 to 500 m' using errcode = 'RD400', hint = 'place_invalid';
    end if;

    if p_stage is null then
        v_radius := coalesce(p_radius_m, (fleet.named_stage_settings()).radius_default_m);
        perform fleet.named_stage_clash(null, v_name, v_g.lat, v_g.lon, v_radius);
        insert into fleet.named_stages(name, aliases, lat, lon, radius_m, source, created_by, updated_by)
        values (v_name, v_aliases, v_g.lat, v_g.lon, v_radius, 'owner', p_actor, p_actor)
        returning * into v_s;
    else
        v_s := fleet.visible_named_stage(p_stage);
        if v_s.status <> 'active' then
            raise exception 'restore the stage before approving onto it' using errcode = 'RD409',
                hint = 'stage_retired';
        end if;
        if p_version is distinct from v_s.version then
            raise exception 'the stage changed since it was read; read it again' using errcode = 'RD409',
                hint = 'version_conflict';
        end if;
        v_radius := coalesce(p_radius_m, v_s.radius_m);
        perform fleet.named_stage_clash(v_s.id, v_name, v_s.lat, v_s.lon, v_radius);
        update fleet.named_stages s
        set name = v_name, aliases = v_aliases, radius_m = v_radius, version = s.version + 1, updated_by = p_actor,
            updated_at = now()
        where s.id = v_s.id
        returning * into v_s;
    end if;

    update fleet.stage_suggestions g
    set status = 'approved', stage_id = v_s.id, decided_by = p_actor, decided_at = now(), decision_note = v_note
    where g.id = v_g.id
    returning * into v_g;
    perform fleet.named_stage_record(v_s, 'approved', v_note, v_g.id);
    perform audit.record(p_actor, v_g.tenant_id, 'fleet.stage_suggestion_approved',
                         jsonb_build_object('suggestion_id', v_g.id, 'stage_id', v_s.id, 'name', v_s.name));
    return fleet.stage_suggestion_row(v_g);
end $$;

-- fleet.stage_suggestion_reject: staff turn a suggestion down, saying why.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_suggestion, p_reason (1 to 300, shown to the fleet).
-- Raises: RD403 from identity.assert_staff; RD404 suggestion_not_found; RD400 note_invalid; RD409 suggestion_state.
-- Invariants: kept as rejected with the reason; the fleet may suggest again. Rejecting a rejected suggestion with the
-- same reason is a retry and changes nothing. Audited in the fleet's activity.
create or replace function fleet.stage_suggestion_reject(p_actor uuid, p_suggestion uuid, p_reason text)
returns fleet.stage_suggestion_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_g fleet.stage_suggestions;
    v_reason text;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    v_reason := fleet.stage_text(p_reason, 300, 'note_invalid');
    if v_reason is null then
        raise exception 'say why, so the fleet knows' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    v_g := fleet.staff_stage_suggestion_lock(p_suggestion);
    if v_g.status = 'rejected' and v_g.decision_note = v_reason then
        return fleet.stage_suggestion_row(v_g);
    end if;
    if v_g.status <> 'open' then
        raise exception 'this suggestion is already decided or withdrawn' using errcode = 'RD409',
            hint = 'suggestion_state';
    end if;
    update fleet.stage_suggestions g
    set status = 'rejected', decided_by = p_actor, decided_at = now(), decision_note = v_reason
    where g.id = v_g.id
    returning * into v_g;
    perform audit.record(p_actor, v_g.tenant_id, 'fleet.stage_suggestion_rejected',
                         jsonb_build_object('suggestion_id', v_g.id, 'reason', v_reason));
    return fleet.stage_suggestion_row(v_g);
end $$;
