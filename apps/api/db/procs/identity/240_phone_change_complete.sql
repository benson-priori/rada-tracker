-- identity.phone_change_complete: verify the code sent to the new phone and switch the user's phone.
-- Callers: rada_api.
-- Parameters: p_actor, p_code_hash.
-- Raises: RD403 actor_unknown, actor_disabled; RD400 hash_invalid.
-- Invariants: outcomes ok (phone replaced, 24 h cooling period, audit and event identity.phone_changed), wrong,
-- expired, locked (5 wrong, 30 minutes), phone_in_use (taken meanwhile). With no code pending (none begun, or the
-- change completed) every code is expired, and nothing is counted or changed. Neither the audit row nor the event
-- carries a full number, only the last three digits: the outbox is read by the worker and is not a privacy
-- boundary. The number that was replaced stays on identity.phone_changes, where only a procedure reaches it, so
-- the notice to the old number is still possible (identity.phone_change_notice, read by the worker); a code sent
-- after the change cannot remove it, only the user's next change can.
create or replace function identity.phone_change_complete(p_actor uuid, p_code_hash text)
returns text
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_c identity.phone_changes;
    v_old text;
    v_outcome text;
begin
    perform identity.actor_kind(p_actor);
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    select * into v_c from identity.phone_changes c where c.user_id = p_actor for update;
    if v_c.user_id is null or v_c.code_hash is null then
        return 'expired';
    end if;
    if v_c.locked_until is not null and v_c.locked_until > now() then
        return 'locked';
    end if;
    if v_c.locked_until is not null then
        v_c.wrong := 0;
        v_c.locked_until := null;
    end if;
    if now() > v_c.expires_at then
        v_outcome := 'expired';
    elsif v_c.code_hash <> p_code_hash then
        v_outcome := 'wrong';
    else
        if exists (select 1 from identity.users u where u.phone = v_c.new_phone) then
            delete from identity.phone_changes c where c.user_id = p_actor;
            return 'phone_in_use';
        end if;
        select u.phone into v_old from identity.users u where u.id = p_actor for update;
        update identity.users u set phone = v_c.new_phone, cooling_until = now() + interval '24 hours', updated_at = now()
        where u.id = p_actor;
        update identity.phone_changes c
        set code_hash = null, old_phone = v_old, completed_at = now(), wrong = 0, locked_until = null, updated_at = now()
        where c.user_id = p_actor;
        perform audit.record(p_actor, null, 'identity.phone_changed',
                             jsonb_build_object('old_last3', right(v_old, 3), 'new_last3', right(v_c.new_phone, 3)));
        perform core.events_append('user:' || p_actor::text, 'identity.phone_changed',
                                   jsonb_build_object('user_id', p_actor, 'old_last3', right(v_old, 3),
                                                      'new_last3', right(v_c.new_phone, 3)));
        perform identity.login_event('phone_change', 'ok', p_actor, v_c.new_phone, null, null);
        return 'ok';
    end if;
    v_c.wrong := v_c.wrong + 1;
    if v_c.wrong >= 5 then
        v_c.locked_until := now() + interval '30 minutes';
        v_outcome := 'locked';
    end if;
    update identity.phone_changes c set wrong = v_c.wrong, locked_until = v_c.locked_until, updated_at = now()
    where c.user_id = p_actor;
    perform identity.login_event('phone_change', v_outcome, p_actor, v_c.new_phone, null, null);
    return v_outcome;
end $$;
