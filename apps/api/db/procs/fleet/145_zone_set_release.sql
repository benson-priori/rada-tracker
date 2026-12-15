-- fleet.zone_set_release: fill a set the owner made with the automatic zones, check it and make it the live geometry.
-- Callers: procedures only (fleet.zone_set_publish, fleet.zone_publish_one), under the tenant's zone set lock and with
-- the tenant's rows readable. Security invoker, so it runs under the RLS context its caller set.
-- Parameters: p_actor, p_tenant, p_set (a set of p_tenant holding only manual zones: its draft, or one inserted as
-- the next published version), p_meta (what the audit row says besides the counts).
-- Raises: RD409 zone_set_empty, zone_set_too_large, main_zone_required.
-- Invariants: the version is the tenant's highest other version plus one. The learned routes of the set published
-- before are carried over (fleet.zone_routes_carry). Audited and announced on the outbox with origin owner.
create or replace function fleet.zone_set_release(p_actor uuid, p_tenant uuid, p_set uuid, p_meta jsonb)
returns fleet.zone_set_t
language plpgsql volatile
security invoker set search_path = pg_catalog, fleet
as $$
declare
    v_fill record;
    v_prev uuid;
    v_version integer;
    v_carry record;
begin
    select * into v_fill from fleet.auto_zones_fill(p_tenant, p_set);
    if v_fill.zones = 0 then
        raise exception 'the draft holds no zones' using errcode = 'RD409', hint = 'zone_set_empty';
    end if;
    if v_fill.zones > 200 then
        raise exception 'a zone set holds at most 200 zones' using errcode = 'RD409', hint = 'zone_set_too_large';
    end if;
    if v_fill.main < 1 then
        raise exception 'at least one zone must be a terminus' using errcode = 'RD409', hint = 'main_zone_required';
    end if;
    select s.id into v_prev from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'published' and s.id <> p_set order by s.version desc limit 1;
    select coalesce(max(s.version), 0) + 1 into v_version from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.id <> p_set;
    update fleet.zone_sets s set status = 'published', version = v_version, published_at = now() where s.id = p_set;
    select * into v_carry from fleet.zone_routes_carry(v_prev, p_set);
    perform audit.record(p_actor, p_tenant, 'fleet.zone_set_published',
                         jsonb_build_object('zone_set_id', p_set, 'version', v_version, 'zones', v_fill.zones,
                                            'capped', v_fill.capped, 'routes', v_carry.carried,
                                            'routes_dropped', v_carry.dropped) || p_meta);
    perform core.events_append('tenant:' || p_tenant::text, 'fleet.zone_set_published',
                               jsonb_build_object('tenant_id', p_tenant, 'zone_set_id', p_set,
                                                  'version', v_version, 'zones', v_fill.zones, 'origin', 'owner'));
    return fleet.zone_set_row(p_set);
end $$;
