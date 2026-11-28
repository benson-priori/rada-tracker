-- identity.phone_change_begin: start a phone change by storing a code for the new number.
-- Callers: rada_api (the app asserts step-up and sends the code to the new phone).
-- Parameters: p_actor (owner user or technician), p_new_phone, p_code_hash, p_ttl (1 minute to 1 hour).
-- Raises: RD403 actor_unknown, actor_disabled, not_mobile_user, cooling_period; RD400 phone_invalid, hash_invalid,
-- lifetime_invalid.
-- Invariants: outcomes sent, limited (3 per hour per user), phone_in_use; every begin counts against the limit
-- before the number is looked up, so a taken number is limited like a free one. A reissue replaces the code and
-- keeps the wrong-attempt counter. Inside the 24 hours after a phone or device change nothing is begun or counted,
-- so a second change cannot replace the number the last one put aside for identity.phone_change_notice.
create or replace function identity.phone_change_begin(p_actor uuid, p_new_phone text, p_code_hash text, p_ttl interval)
returns text
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    if not (identity.actor_kind(p_actor) is not null and identity.holds_kind(p_actor, array['owner_user', 'technician'])) then
        raise exception 'only owner users and technicians change phones' using errcode = 'RD403', hint = 'not_mobile_user';
    end if;
    if exists (select 1 from identity.users u where u.id = p_actor and u.cooling_until > now()) then
        raise exception 'in the cooling period after a phone or device change' using errcode = 'RD403', hint = 'cooling_period';
    end if;
    if not identity.phone_ok(p_new_phone) then
        raise exception 'phone must be +254 and 9 digits' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_ttl is null or p_ttl < interval '1 minute' or p_ttl > interval '1 hour' then
        raise exception 'ttl must be 1 minute to 1 hour' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    if not (select r.allowed from identity.rate_limit_hit('phone_change:' || p_actor::text, 3600, 3) r) then
        return 'limited';
    end if;
    if exists (select 1 from identity.users u where u.phone = p_new_phone) then
        return 'phone_in_use';
    end if;
    insert into identity.phone_changes(user_id, new_phone, code_hash, expires_at)
    values (p_actor, p_new_phone, p_code_hash, now() + p_ttl)
    on conflict (user_id) do update
        set new_phone = excluded.new_phone, code_hash = excluded.code_hash, expires_at = excluded.expires_at, updated_at = now();
    perform identity.login_event('phone_change', 'sent', p_actor, p_new_phone, null, null);
    return 'sent';
end $$;
