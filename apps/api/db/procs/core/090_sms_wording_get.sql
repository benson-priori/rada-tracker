-- core.sms_wording_get: the text in force for one SMS key, read at every send.
-- Callers: rada_api (sign-in, step-up and phone-change codes, invites), rada_worker (notifications, the old-number
-- notice).
-- Parameters: p_key (a catalogue key, e.g. identity.sign_in_code).
-- Raises: nothing.
-- Invariants: no row for an unknown key, so the reader falls back to its seed in code. The text is not a secret
-- and carries no tenant, so there is no actor: the sender is a process, not a person.
create or replace function core.sms_wording_get(p_key text)
returns table(text text, version integer)
language sql stable
security definer set search_path = pg_catalog, core
as $$
    select w.body, w.version from core.sms_wordings w where w.key = p_key
$$;
