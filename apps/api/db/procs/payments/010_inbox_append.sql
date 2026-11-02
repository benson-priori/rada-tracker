-- payments.inbox_append: take a payment notification exactly as it arrived, before anyone judges it.
-- Callers: rada_api (the Daraja and SMS webhooks).
-- Parameters: p_source (daraja_c2b | daraja_billing | daraja_status | sms | manual; daraja_billing is the billing
-- confirmation URL, with its own path secret), p_raw (the request body as bytes),
-- p_headers (the headers worth keeping, never an Authorization value), p_peer (the client address),
-- p_door_shortcode (the shortcode in the Daraja path the body came in on; null for any other door).
-- Raises: RD400 source_invalid, raw_too_large, headers_invalid, door_invalid.
-- Invariants: this procedure never refuses on content. A malformed body, a duplicate confirmation and an
-- outright attack all become rows, because a payment we cannot parse today is one we must still find tomorrow.
-- It therefore validates only what would make the row unusable: the source, the size and the header shape.
-- Deduplication is deliberately not here: two confirmations of one TransID are both evidence, and only
-- payments.job_process_inbox decides that one of them is a payment. The row is its own audit record, so there
-- is no audit.record call and no outbox event on the hot webhook path. The door is not content: the route has
-- already checked its secret, so a malformed door is a caller bug and is refused.
drop function if exists payments.inbox_append(text, bytea, jsonb, text);
create or replace function payments.inbox_append(p_source text, p_raw bytea, p_headers jsonb default '{}'::jsonb,
                                                 p_peer text default null, p_door_shortcode text default null)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_id bigint;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_source not in ('daraja_c2b', 'daraja_billing', 'daraja_status', 'sms', 'manual') then
        raise exception 'unknown payment source' using errcode = 'RD400', hint = 'source_invalid';
    end if;
    if p_raw is null or length(p_raw) not between 1 and 65536 then
        raise exception 'the body must be 1 byte to 64 KiB' using errcode = 'RD400', hint = 'raw_too_large';
    end if;
    if jsonb_typeof(coalesce(p_headers, '{}'::jsonb)) <> 'object'
       or length(coalesce(p_headers, '{}'::jsonb)::text) > 8192 then
        raise exception 'headers must be a json object under 8 KiB' using errcode = 'RD400', hint = 'headers_invalid';
    end if;
    if p_door_shortcode is not null
       and (p_door_shortcode !~ '^[0-9]{5,7}$' or p_source not in ('daraja_c2b', 'daraja_billing')) then
        raise exception 'a door is a 5 to 7 digit shortcode on a Daraja confirmation'
            using errcode = 'RD400', hint = 'door_invalid';
    end if;
    insert into payments.inbox(source, raw, headers, peer, door_shortcode)
    values (p_source, p_raw, coalesce(p_headers, '{}'::jsonb), left(p_peer, 64), p_door_shortcode)
    returning id into v_id;
    return v_id;
end $$;
