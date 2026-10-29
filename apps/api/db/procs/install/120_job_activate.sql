-- install.job_activate: finish the install. One transaction: all of it, or nothing.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician), p_job.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found, vehicle_not_found, device_not_found;
-- RD409 job_state, job_no_device, checks_incomplete, checks_unproven, photos_missing, device_in_use,
-- device_retired.
-- Invariants: the device link, the commissioning, the job status, the request status and both events commit
-- together or not at all, because a half-finished activation is the one state nobody can recover from in the
-- field: a vehicle live in the app with no device link, or a device linked with no subscription.
-- The four safety checks (power, ignition, gps, sim) must each have a pass, and the message names the missing
-- ones so the technician's screen can list them. Each pass is then held to install.check_evidence again, the rule
-- job_record_check applied, because activation is what starts billing: a pass stored before this rule existed,
-- or a unit whose SIM was quarantined since, does not go live. A before and an after photo must exist. The device link goes
-- through fleet.link_device, the same code path a tenant uses, so the one-open-link rules cannot diverge; the job
-- is marked live first, because link_device refuses a unit scanned on a job still running checks.
-- A unit still in Rada's stock (no tenant) becomes the job's tenant's here, just before the link, because a
-- technician fits whichever stock unit is in the bag and activation is the moment it starts to be billed; it is
-- online or assigned by its connection, its latest report moves with it so the owner sees the vehicle at once, and
-- the move is audited with the job. A unit the tenant already holds is left as it is.
-- Calling it again on a live job returns the job unchanged, because the phone will retry.
create or replace function install.job_activate(p_actor uuid, p_job uuid)
returns install.job_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
    v_plate text;
    v_missing text;
    v_photos integer;
    v_link fleet.vehicle_devices;
begin
    v_j := install.visible_job(p_actor, p_job, true, true);
    if v_j.status = 'live' then
        return install.job_row(p_job);
    end if;
    if v_j.status <> 'checks_running' then
        raise exception 'the job is %', v_j.status using errcode = 'RD409', hint = 'job_state';
    end if;
    if v_j.imei is null then
        raise exception 'scan a tracker first' using errcode = 'RD409', hint = 'job_no_device';
    end if;
    select string_agg(k.kind, ', ' order by k.kind) into v_missing
    from unnest(array['power', 'ignition', 'gps', 'sim']) as k(kind)
    where not exists (select 1 from install.job_checks c
                      where c.job_id = p_job and c.kind = k.kind and c.result = 'pass');
    if v_missing is not null then
        raise exception 'these checks have no pass: %', v_missing
            using errcode = 'RD409', hint = 'checks_incomplete';
    end if;
    select string_agg(k.kind || ' (' || e.why || ')', ', ' order by k.kind) into v_missing
    from unnest(array['power', 'ignition', 'gps', 'sim']) as k(kind)
    cross join lateral (select install.check_evidence(p_job, k.kind) as why) e
    where e.why <> 'proven';
    if v_missing is not null then
        raise exception 'telemetry does not prove: %', v_missing using errcode = 'RD409', hint = 'checks_unproven';
    end if;
    select count(*) into v_photos from install.job_photos p where p.job_id = p_job and p.kind in ('before', 'after');
    if v_photos < 2 then
        raise exception 'a before and an after photo are required' using errcode = 'RD409', hint = 'photos_missing';
    end if;
    select r.plate, coalesce(j.vehicle_id, v.id) into v_plate, v_j.vehicle_id
    from install.jobs j
    join install.requests r on r.id = j.request_id
    left join fleet.vehicles v on v.plate = r.plate and v.tenant_id = j.tenant_id
    where j.id = p_job;
    if v_j.vehicle_id is null then
        raise exception 'the vehicle % does not exist yet', v_plate
            using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    update install.jobs j
    set status = 'live', vehicle_id = v_j.vehicle_id, activated_at = now(), updated_at = now()
    where j.id = p_job;
    update devices.devices d
    set tenant_id = v_j.tenant_id, status = case when d.online then 'online' else 'assigned' end, updated_at = now()
    where d.imei = v_j.imei and d.status = 'stock' and d.tenant_id is null;
    if found then
        update telemetry.latest l set tenant_id = v_j.tenant_id where l.imei = v_j.imei and l.tenant_id is null;
        perform audit.record(p_actor, v_j.tenant_id, 'devices.device_allocated',
                             jsonb_build_object('imei', v_j.imei, 'job_id', p_job, 'from', 'stock'));
    end if;
    v_link := fleet.link_device(v_j.tenant_id, v_j.vehicle_id, v_j.imei, p_actor);
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    update devices.devices d set commissioned_at = coalesce(d.commissioned_at, now()), updated_at = now()
    where d.imei = v_j.imei;
    update install.requests r set status = 'done', vehicle_id = v_j.vehicle_id, updated_at = now()
    where r.id = v_j.request_id;
    perform audit.record(p_actor, v_j.tenant_id, 'install.job_activated',
                         jsonb_build_object('job_id', p_job, 'vehicle_id', v_j.vehicle_id, 'imei', v_j.imei,
                                            'link_id', v_link.id));
    perform core.events_append('install:' || v_j.request_id::text, 'install.job_activated',
                               jsonb_build_object('tenant_id', v_j.tenant_id, 'job_id', p_job,
                                                  'vehicle_id', v_j.vehicle_id, 'plate', v_plate,
                                                  'imei', v_j.imei));
    perform core.events_append('tenant:' || v_j.tenant_id::text, 'install.owner_notified',
                               jsonb_build_object('tenant_id', v_j.tenant_id, 'vehicle_id', v_j.vehicle_id,
                                                  'plate', v_plate, 'what', 'vehicle_live'));
    return install.job_row(p_job);
end $$;
