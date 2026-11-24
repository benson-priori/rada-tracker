-- devices.enqueue_command: queue a Codec 12 text command for a tracker.
-- Callers: rada_api.
-- Parameters: p_actor, p_tenant (null = acting as staff), p_imei, p_text (1..1000 printable ASCII chars after
-- trim), p_source (1..32 chars, for example cli, api, install).
-- Raises: RD400 command_length, command_not_ascii, source_invalid; tenant path RD403 actor_unknown,
-- actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off (the package lacks
-- remote_commands), RD404 device_not_found, RD403 command_not_allowed, param_not_allowed; staff path RD403
-- actor_unknown, actor_disabled, not_staff, permission_denied, RD404 device_unknown (never gated by package); both
-- RD409 device_retired.
-- Invariants: a tenant member can only reach devices of that tenant and only with verbs in
-- devices.command_verbs marked tenant_allowed (configuration-changing verbs are staff-only); a tenant's getparam
-- names one or more ;-separated parameter ids, each on devices.tenant_readable_params, so no tenant reads a
-- tracker's access secrets; the command inherits the device's tenant_id; every enqueue is audited, with the
-- secrets in the text masked.
create or replace function devices.enqueue_command(p_actor uuid, p_tenant uuid, p_imei text, p_text text, p_source text)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_text text := btrim(p_text);
    v_verb text;
    v_dev devices.devices%rowtype;
    v_id bigint;
    v_ids text[];
begin
    if v_text is null or length(v_text) < 1 or length(v_text) > 1000 then
        raise exception 'command must be 1 to 1000 characters' using errcode = 'RD400', hint = 'command_length';
    end if;
    if v_text !~ '^[ -~]+$' then
        raise exception 'command must be printable ASCII' using errcode = 'RD400', hint = 'command_not_ascii';
    end if;
    if p_source is null or length(p_source) < 1 or length(p_source) > 32 then
        raise exception 'source must be 1 to 32 characters' using errcode = 'RD400', hint = 'source_invalid';
    end if;
    v_verb := lower(split_part(v_text, ' ', 1));
    if p_tenant is null then
        perform identity.assert_staff(p_actor, 'inventory_edit');
        select * into v_dev from devices.devices where imei = p_imei;
        if not found then
            raise exception 'device not in inventory' using errcode = 'RD404', hint = 'device_unknown';
        end if;
    else
        perform tenancy.assert_member(p_actor, p_tenant, 'commands_send');
        perform billing.require_feature(p_tenant, 'remote_commands');
        select * into v_dev from devices.devices where imei = p_imei and tenant_id = p_tenant;
        if not found then
            raise exception 'device not found' using errcode = 'RD404', hint = 'device_not_found';
        end if;
        if not exists (select 1 from devices.command_verbs where verb = v_verb and tenant_allowed) then
            raise exception 'command % is not available to tenants', v_verb using errcode = 'RD403', hint = 'command_not_allowed';
        end if;
        if v_verb = 'getparam' then
            v_ids := string_to_array(btrim(substr(v_text, length(v_verb) + 1)), ';');
            if cardinality(v_ids) = 0 or exists (
                select 1 from unnest(v_ids) i
                where case when btrim(i) ~ '^[0-9]{1,5}$'
                           then not exists (select 1 from devices.tenant_readable_params p
                                            where p.param_id = btrim(i)::integer)
                           else true end
            ) then
                raise exception 'getparam reads only the parameters open to tenants' using errcode = 'RD403', hint = 'param_not_allowed';
            end if;
        end if;
    end if;
    if v_dev.status = 'retired' then
        raise exception 'device is retired' using errcode = 'RD409', hint = 'device_retired';
    end if;
    insert into devices.commands(imei, tenant_id, command, source, actor)
    values (v_dev.imei, v_dev.tenant_id, v_text, p_source, p_actor)
    returning id into v_id;
    perform audit.record(p_actor, v_dev.tenant_id, 'devices.command_enqueued',
        jsonb_build_object('command_id', v_id, 'imei', v_dev.imei, 'command', devices.mask_secrets(v_text),
                           'source', p_source));
    return v_id;
end $$;
