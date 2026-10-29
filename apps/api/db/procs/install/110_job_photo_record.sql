-- install.job_photo_record: record the metadata of a photo the app has uploaded.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician), p_job, p_kind (before | after | plate | mounting),
-- p_storage_key, p_sha256 (hex), p_bytes, p_content_type.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found; RD409 job_state, photo_reused;
-- RD400 photo_invalid.
-- Invariants: the database holds metadata, never an image. One row per kind per job, and the same digest twice
-- of one kind on one job is a no-op, so an upload retried on a dropped connection does not leave two rows or two
-- charges to object storage. The same digest under another kind is refused: one image cannot be both the before
-- and the after of a mount, which is what the two photos are there to show. Audited.
create or replace function install.job_photo_record(p_actor uuid, p_job uuid, p_kind text, p_storage_key text,
                                                    p_sha256 text, p_bytes integer, p_content_type text)
returns install.job_photo_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
    v_p install.job_photos;
begin
    v_j := install.visible_job(p_actor, p_job, true, true);
    if v_j.status <> 'checks_running' then
        raise exception 'the job is %', v_j.status using errcode = 'RD409', hint = 'job_state';
    end if;
    if p_kind is null or p_kind not in ('before', 'after', 'plate', 'mounting')
       or p_storage_key is null or length(p_storage_key) not between 1 and 200
       or p_sha256 is null or p_sha256 !~ '^[0-9a-f]{64}$'
       or p_bytes is null or p_bytes not between 1 and 20000000
       or p_content_type is null or p_content_type not in ('image/jpeg', 'image/png') then
        raise exception 'a photo is a kind, a key, a sha256, a size and a jpeg or png content type'
            using errcode = 'RD400', hint = 'photo_invalid';
    end if;
    select * into v_p from install.job_photos p where p.job_id = p_job and p.sha256 = p_sha256;
    if v_p.id is not null and v_p.kind <> p_kind then
        raise exception 'that photo is already the % photo of this job', v_p.kind
            using errcode = 'RD409', hint = 'photo_reused';
    end if;
    if v_p.id is not null then
        return (v_p.id, v_p.job_id, v_p.kind, v_p.storage_key, v_p.sha256, v_p.bytes,
                v_p.content_type, v_p.at)::install.job_photo_t;
    end if;
    insert into install.job_photos(tenant_id, job_id, kind, storage_key, sha256, bytes, content_type, by_user)
    values (v_j.tenant_id, p_job, p_kind, p_storage_key, p_sha256, p_bytes, p_content_type, p_actor)
    on conflict (job_id, kind) do update
        set storage_key = excluded.storage_key, sha256 = excluded.sha256, bytes = excluded.bytes,
            content_type = excluded.content_type, at = now(), by_user = excluded.by_user
    returning * into v_p;
    perform audit.record(p_actor, v_j.tenant_id, 'install.job_photo_recorded',
                         jsonb_build_object('job_id', p_job, 'kind', p_kind, 'sha256', p_sha256, 'bytes', p_bytes));
    return (v_p.id, v_p.job_id, v_p.kind, v_p.storage_key, v_p.sha256, v_p.bytes,
            v_p.content_type, v_p.at)::install.job_photo_t;
end $$;
