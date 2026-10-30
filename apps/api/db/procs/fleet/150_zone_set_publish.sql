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
create or replace function fleet.zone_set_publish(p_actor uuid, p_tenant uuid)
returns fleet.zone_set_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_draft uuid;
    v_zones integer;
    v_main integer;
    v_version integer;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    select s.id into v_draft from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'draft' for update;
    if v_draft is null then
        raise exception 'there is no draft to publish' using errcode = 'RD409', hint = 'zone_set_empty';
    end if;
    select count(*), count(*) filter (where z.main) into v_zones, v_main
    from fleet.zones z where z.zone_set_id = v_draft;
    if v_zones = 0 then
        raise exception 'the draft holds no zones' using errcode = 'RD409', hint = 'zone_set_empty';
    end if;
    if v_zones > 200 then
        raise exception 'a zone set holds at most 200 zones' using errcode = 'RD409', hint = 'zone_set_too_large';
    end if;
    if v_main < 1 then
        raise exception 'at least one zone must be a terminus' using errcode = 'RD409', hint = 'main_zone_required';
    end if;
    select coalesce(max(s.version), 0) + 1 into v_version from fleet.zone_sets s where s.tenant_id = p_tenant;
    update fleet.zone_sets s set status = 'published', version = v_version, published_at = now() where s.id = v_draft;
    perform audit.record(p_actor, p_tenant, 'fleet.zone_set_published',
                         jsonb_build_object('zone_set_id', v_draft, 'version', v_version, 'zones', v_zones));
    perform core.events_append('tenant:' || p_tenant::text, 'fleet.zone_set_published',
                               jsonb_build_object('tenant_id', p_tenant, 'zone_set_id', v_draft,
                                                  'version', v_version, 'zones', v_zones));
    return fleet.zone_set_row(v_draft);
end $$;
