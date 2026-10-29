-- identity.sessions_list: the live sessions of the actor, newest first, never a hash.
-- Callers: rada_api.
-- Parameters: p_actor.
-- Raises: RD403 actor_unknown, actor_disabled.
-- Invariants: a session is listed while it is not revoked and inside its idle and absolute lifetimes (an expired
-- access token alone does not end a session; refresh can renew it); trusted_until is the absolute expiry of a
-- trusted session.
create or replace function identity.sessions_list(p_actor uuid)
returns setof identity.session_t
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    perform identity.actor_kind(p_actor);
    return query
        select s.id, s.kind, s.device_id, d.name, s.created_at, s.last_seen,
               case when s.trusted then s.absolute_expires_at end, s.user_agent
        from identity.sessions s
        left join identity.devices d on d.id = s.device_id
        where s.user_id = p_actor and s.revoked_at is null
          and now() <= s.absolute_expires_at and now() <= s.last_seen + make_interval(secs => s.idle_seconds)
        order by s.created_at desc;
end $$;
