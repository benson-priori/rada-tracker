-- fleet.named_stage_row: a named stage as the API shows it.
-- Callers: procedures only.
create or replace function fleet.named_stage_row(p_s fleet.named_stages)
returns fleet.named_stage_t
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select p_s.id, p_s.name, p_s.aliases, p_s.lat, p_s.lon, p_s.radius_m, p_s.source, p_s.catalogue, p_s.stop_id,
           p_s.status, p_s.version, p_s.created_at, p_s.updated_at,
           (select u.name from identity.users u where u.id = p_s.updated_by)
$$;

-- fleet.stage_suggestion_row: a fleet's suggestion as the API shows it, with the approved stage's name now.
-- Callers: procedures only. Reads tenancy.tenants and fleet.named_stages under the caller's RLS context: a fleet's
-- own row and the platform's stages are both visible to it.
create or replace function fleet.stage_suggestion_row(p_s fleet.stage_suggestions)
returns fleet.stage_suggestion_t
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select p_s.id, p_s.tenant_id, (select t.name from tenancy.tenants t where t.id = p_s.tenant_id), p_s.zone_id,
           p_s.zone_name, p_s.lat, p_s.lon, p_s.name, p_s.note, p_s.status, p_s.suggested_at,
           (select u.name from identity.users u where u.id = p_s.suggested_by), p_s.decided_at, p_s.decision_note,
           p_s.stage_id, (select n.name from fleet.named_stages n where n.id = p_s.stage_id)
$$;

-- fleet.named_stage_record: append the version row of a stage as it now stands, and audit the change.
-- Callers: procedures only, after each insert or update of fleet.named_stages, in the same transaction.
-- Parameters: p_s (the row as written), p_change (created, edited, approved, retired or restored), p_reason (why, as
-- the staff member gave it; null only on an approval with no note), p_suggestion (the suggestion approved, or null).
-- Invariants: one version row per version of the stage, so the history is complete by construction; the audit row
-- names the stage, its version and the change, never the whole row.
create or replace function fleet.named_stage_record(p_s fleet.named_stages, p_change text, p_reason text,
                                                    p_suggestion uuid)
returns void
language plpgsql volatile
set search_path = pg_catalog, fleet
as $$
begin
    insert into fleet.named_stage_versions(stage_id, version, change, name, aliases, lat, lon, radius_m, status, reason,
                                           suggestion_id, changed_by, changed_at)
    values (p_s.id, p_s.version, p_change, p_s.name, p_s.aliases, p_s.lat, p_s.lon, p_s.radius_m, p_s.status,
            p_reason, p_suggestion, p_s.updated_by, p_s.updated_at);
    perform audit.record(p_s.updated_by, null, 'fleet.named_stage_' || p_change,
                         jsonb_build_object('stage_id', p_s.id, 'version', p_s.version, 'name', p_s.name,
                                            'suggestion_id', p_suggestion));
end $$;

-- fleet.named_stage_clash: refuse a second active stage with the same name at the same place.
-- Callers: procedures only, under the named stages lock (fleet.named_stages_lock).
-- Parameters: p_self (the stage being written, or null for a new one), p_name, p_lat, p_lon, p_radius_m.
-- Raises: RD409 stage_exists.
-- Invariants: the same place is a centre inside either stage's radius; ignoring case. Two stages may share a name
-- when they are apart (a "Total" stage is in many places); one place may hold two names only as name and alias.
create or replace function fleet.named_stage_clash(p_self uuid, p_name text, p_lat double precision,
                                                   p_lon double precision, p_radius_m integer)
returns void
language plpgsql stable
set search_path = pg_catalog, fleet
as $$
begin
    if exists (select 1 from fleet.named_stages s
               where s.status = 'active' and s.id is distinct from p_self and lower(s.name) = lower(p_name)
                 and fleet.distance_m(s.lat, s.lon, p_lat, p_lon) <= greatest(s.radius_m, p_radius_m)) then
        raise exception 'an active stage of that name is already at this place; edit it instead'
            using errcode = 'RD409', hint = 'stage_exists';
    end if;
end $$;

-- fleet.named_stages_lock: take turns on every write to the named stages.
-- Callers: procedures only, first thing in each writer. Staff write stages a few times a day, so one transaction
-- lock is cheaper than a constraint the clash rule cannot be written as.
create or replace function fleet.named_stages_lock()
returns void
language sql volatile
set search_path = pg_catalog
as $$
    select pg_advisory_xact_lock(hashtextextended('fleet.named_stages', 0))
$$;

-- fleet.named_stage_settings: the staff-set rules of named stages, the seeded row.
-- Callers: procedures only.
create or replace function fleet.named_stage_settings()
returns fleet.stage_name_settings
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select s.* from fleet.stage_name_settings s where s.id
$$;
