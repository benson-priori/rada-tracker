-- identity.staff_phone_set: give a staff user the phone their security alerts are texted to, or replace it.
-- Callers: rada_api.
-- Parameters: p_actor (staff_manage), p_user (a staff user), p_phone (+254 and 9 digits; never null, so it cannot
-- clear a phone).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 user_unknown; RD400 phone_invalid;
-- RD409 phone_in_use.
-- Invariants: the number is unique across users (the users.phone index is the arbiter), so a concurrent set of the
-- same number is phone_in_use, never a raw unique violation. Audited every time, never with the number. The app
-- refuses staff SMS step-up, so the phone receives identity.security_alert_recipients' texts, and whoever holds it
-- reads them: a change raises the security alert staff_trust_reset with what = phone, and a replace also restarts
-- the user's 72 hours (identity.staff_trusted). A first set from null keeps them; the same number again does neither.
create or replace function identity.staff_phone_set(p_actor uuid, p_user uuid, p_phone text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_old text;
    v_trusted timestamptz;
begin
    perform identity.assert_staff(p_actor, 'staff_manage');
    select u.phone into v_old from identity.users u where u.id = p_user and identity.holds_kind(u.id, array['staff']) for update;
    if not found then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_phone is null or not identity.phone_ok(p_phone) then
        raise exception 'phone must be +254 and 9 digits' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    if p_phone is distinct from v_old then
        begin
            update identity.users u set phone = p_phone, updated_at = now(),
                trusted_from = case when v_old is null then u.trusted_from else now() end
            where u.id = p_user
            returning u.trusted_from into v_trusted;
        exception when unique_violation then
            raise exception 'phone already registered' using errcode = 'RD409', hint = 'phone_in_use';
        end;
    end if;
    perform audit.record(p_actor, null, 'identity.staff_phone_set', jsonb_build_object(
        'user_id', p_user, 'had_phone', v_old is not null, 'changed', p_phone is distinct from v_old));
    if p_phone is distinct from v_old then
        perform core.security_alert('staff_trust_reset', 'medium', p_user::text, jsonb_build_object(
            'actor', p_actor, 'user', p_user, 'what', 'phone', 'had_phone', v_old is not null,
            'trusted_from', v_trusted));
    end if;
end $$;
