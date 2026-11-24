-- fleet.zone_set_publish: make the tenant's draft the live geometry, as a new version.
-- Callers: rada_api.
-- Parameters: p_actor (member with zones_edit), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD409 zone_set_empty, zone_set_too_large, main_zone_required.
-- Invariants: the previously published set is kept as history, because a trip records the version it was
-- computed under and must stay explainable. The version is the tenant's previous maximum plus one, taken under
-- the row lock of the draft, so two publishes cannot collide on the unique index. At least one main zone is
-- required: a main zone is a terminus, where an arriving trip closes as done, and a two-ended route marks both of
-- its stages. Audited and announced on the outbox so the worker can recompute.
-- The automatic zones: under the tenant's zone set lock (fleet.zone_set_auto_publish takes it too), an automatic zone
-- of the set the draft was copied from that the draft no longer holds is recorded as removed, and one the draft
-- changed as edited, so the system never brings it back or undoes the change. Then the draft's automatic zones are
-- rebuilt from the layer by fleet.auto_zones_fill, and the checks run on the filled set. A tenant with no automatic
-- layer and no overrides publishes exactly its draft.
-- The learned routes of the set published before are carried onto the new one where both ends still stand for two
-- termini (fleet.zone_routes_carry); the audit row counts those carried and dropped.
create or replace function fleet.zone_set_publish(p_actor uuid, p_tenant uuid)
returns fleet.zone_set_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_draft uuid;
    v_base uuid;
    v_zones integer;
    v_main integer;
    v_version integer;
    v_removed integer := 0;
    v_edited integer := 0;
    v_fill record;
    v_prev uuid;
    v_carry record;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    perform pg_advisory_xact_lock(hashtextextended('fleet.zone_set:' || p_tenant::text, 0));
    select s.id, s.based_on into v_draft, v_base from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'draft' for update;
    if v_draft is null then
        raise exception 'there is no draft to publish' using errcode = 'RD409', hint = 'zone_set_empty';
    end if;
    if v_base is not null then
        insert into fleet.zone_overrides as o(tenant_id, auto_key, kind, name, lat, lon, radius_m, main, zone_set_id,
                                              decided_by)
        select p_tenant, b.auto_key, 'removed', null, b.lat, b.lon, b.radius_m, b.main, v_draft, p_actor
        from fleet.zones b
        where b.zone_set_id = v_base and b.auto_key is not null
          and not exists (select 1 from fleet.zones d where d.zone_set_id = v_draft and d.auto_key = b.auto_key)
        on conflict (tenant_id, auto_key) do update
            set kind = excluded.kind, name = null, lat = excluded.lat, lon = excluded.lon,
                radius_m = excluded.radius_m, main = excluded.main, zone_set_id = excluded.zone_set_id,
                decided_by = excluded.decided_by, decided_at = now();
        get diagnostics v_removed = row_count;
        insert into fleet.zone_overrides as o(tenant_id, auto_key, kind, name, lat, lon, radius_m, main, zone_set_id,
                                              decided_by)
        select p_tenant, d.auto_key, 'edited', d.name, d.lat, d.lon, d.radius_m, d.main, v_draft, p_actor
        from fleet.zones d
        join fleet.zones b on b.zone_set_id = v_base and b.auto_key = d.auto_key
        where d.zone_set_id = v_draft
          and (d.name, d.lat, d.lon, d.radius_m, d.main) is distinct from (b.name, b.lat, b.lon, b.radius_m, b.main)
        on conflict (tenant_id, auto_key) do update
            set kind = excluded.kind, name = excluded.name, lat = excluded.lat, lon = excluded.lon,
                radius_m = excluded.radius_m, main = excluded.main, zone_set_id = excluded.zone_set_id,
                decided_by = excluded.decided_by, decided_at = now();
        get diagnostics v_edited = row_count;
    end if;
    delete from fleet.zones z where z.zone_set_id = v_draft and z.auto_key is not null;
    select * into v_fill from fleet.auto_zones_fill(p_tenant, v_draft);
    v_zones := v_fill.zones;
    v_main := v_fill.main;
    if v_zones = 0 then
        raise exception 'the draft holds no zones' using errcode = 'RD409', hint = 'zone_set_empty';
    end if;
    if v_zones > 200 then
        raise exception 'a zone set holds at most 200 zones' using errcode = 'RD409', hint = 'zone_set_too_large';
    end if;
    if v_main < 1 then
        raise exception 'at least one zone must be a terminus' using errcode = 'RD409', hint = 'main_zone_required';
    end if;
    select s.id into v_prev from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    select coalesce(max(s.version), 0) + 1 into v_version from fleet.zone_sets s where s.tenant_id = p_tenant;
    update fleet.zone_sets s set status = 'published', version = v_version, published_at = now() where s.id = v_draft;
    select * into v_carry from fleet.zone_routes_carry(v_prev, v_draft);
    perform audit.record(p_actor, p_tenant, 'fleet.zone_set_published',
                         jsonb_build_object('zone_set_id', v_draft, 'version', v_version, 'zones', v_zones,
                                            'removed', v_removed, 'edited', v_edited, 'capped', v_fill.capped,
                                            'routes', v_carry.carried, 'routes_dropped', v_carry.dropped));
    perform core.events_append('tenant:' || p_tenant::text, 'fleet.zone_set_published',
                               jsonb_build_object('tenant_id', p_tenant, 'zone_set_id', v_draft,
                                                  'version', v_version, 'zones', v_zones, 'origin', 'owner'));
    return fleet.zone_set_row(v_draft);
end $$;
