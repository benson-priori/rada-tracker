-- payments.inbox_mark_parsed: the adapter read the body and normalised it for the matcher.
-- Callers: rada_api.
-- Parameters: p_inbox, p_trans_id, p_parsed (amount_cents as an integer, trans_time as UTC, shortcode, an
-- optional account_ref and a masked payer).
-- Returns: the verdict, 'parsed' or 'mismatch'.
-- Raises: RD404 inbox_not_found; RD409 inbox_state; RD400 trans_id_invalid, parsed_invalid.
-- Invariants: only a row still `new` may be judged, so a late duplicate of the same webhook cannot overwrite a
-- verdict. The raw bytes are untouched; the trigger on the table would refuse it anyway. A body paid to another
-- shortcode than the door it came in on is a mismatch whoever judges it, through inbox_mark_mismatch and its
-- alert; trans_id and parsed are kept as evidence, and nothing is raised, because the verdict is recorded.
do $$ begin
    if pg_get_function_result(to_regprocedure('payments.inbox_mark_parsed(bigint, text, jsonb)')) = 'void' then
        drop function payments.inbox_mark_parsed(bigint, text, jsonb);
    end if;
end $$;
create or replace function payments.inbox_mark_parsed(p_inbox bigint, p_trans_id text, p_parsed jsonb)
returns text
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_status text;
    v_door text;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_trans_id is null or p_trans_id !~ '^[A-Za-z0-9]{1,40}$' then
        raise exception 'a trans id is 1..40 alphanumeric characters'
            using errcode = 'RD400', hint = 'trans_id_invalid';
    end if;
    if jsonb_typeof(coalesce(p_parsed, 'null'::jsonb)) <> 'object' or length(p_parsed::text) > 8192
       or (p_parsed ->> 'amount_cents') is null or (p_parsed ->> 'trans_time') is null then
        raise exception 'parsed needs amount_cents and trans_time' using errcode = 'RD400', hint = 'parsed_invalid';
    end if;
    select i.status, i.door_shortcode into v_status, v_door from payments.inbox i where i.id = p_inbox for update;
    if v_status is null then
        raise exception 'no such inbox row' using errcode = 'RD404', hint = 'inbox_not_found';
    end if;
    if v_status <> 'new' then
        raise exception 'the inbox row is %', v_status using errcode = 'RD409', hint = 'inbox_state';
    end if;
    if v_door is not null and (p_parsed ->> 'shortcode') is distinct from v_door then
        perform payments.inbox_mark_mismatch(p_inbox, 'shortcode_mismatch');
        update payments.inbox i set trans_id = p_trans_id, parsed = p_parsed where i.id = p_inbox;
        return 'mismatch';
    end if;
    update payments.inbox i set status = 'parsed', trans_id = p_trans_id, parsed = p_parsed where i.id = p_inbox;
    return 'parsed';
end $$;

-- payments.inbox_mark_unparseable: the body could not be read.
-- Callers: rada_api.
-- Parameters: p_inbox, p_error (up to 200 characters of why).
-- Raises: RD404 inbox_not_found; RD409 inbox_state.
-- Invariants: the raw bytes stay, because an unparseable body is the input to the next version of the parser.
create or replace function payments.inbox_mark_unparseable(p_inbox bigint, p_error text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_status text;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select i.status into v_status from payments.inbox i where i.id = p_inbox for update;
    if v_status is null then
        raise exception 'no such inbox row' using errcode = 'RD404', hint = 'inbox_not_found';
    end if;
    if v_status <> 'new' then
        raise exception 'the inbox row is %', v_status using errcode = 'RD409', hint = 'inbox_state';
    end if;
    update payments.inbox i set status = 'unparseable', error = left(p_error, 200), processed_at = now()
    where i.id = p_inbox;
end $$;

-- payments.inbox_mark_mismatch: the body's signature did not match.
-- Callers: rada_api.
-- Parameters: p_inbox, p_error.
-- Raises: RD404 inbox_not_found; RD409 inbox_state.
-- Invariants: a body that fails a signature check is either a bug in our adapter or someone probing the
-- webhook, so this also raises a security alert rather than only recording a status. The bytes stay as
-- evidence.
create or replace function payments.inbox_mark_mismatch(p_inbox bigint, p_error text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_status text;
    v_peer text;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select i.status, i.peer into v_status, v_peer from payments.inbox i where i.id = p_inbox for update;
    if v_status is null then
        raise exception 'no such inbox row' using errcode = 'RD404', hint = 'inbox_not_found';
    end if;
    if v_status <> 'new' then
        raise exception 'the inbox row is %', v_status using errcode = 'RD409', hint = 'inbox_state';
    end if;
    update payments.inbox i set status = 'mismatch', error = left(p_error, 200), processed_at = now()
    where i.id = p_inbox;
    perform core.security_alert('payment_signature_mismatch', 'high', coalesce(v_peer, 'unknown'),
                                jsonb_build_object('inbox_id', p_inbox, 'error', left(p_error, 200)));
end $$;

-- payments.status_result_append: what Safaricom says about a transaction we asked about.
-- Callers: rada_api.
-- Parameters: p_trans_id, p_conversation_id, p_raw.
-- Raises: RD400 raw_invalid.
-- Invariants: idempotent on (trans_id, conversation_id), so a retried status query does not accumulate rows.
-- Kept next to the inbox because it answers a question rather than reporting a payment.
create or replace function payments.status_result_append(p_trans_id text, p_conversation_id text, p_raw jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_id bigint;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if jsonb_typeof(coalesce(p_raw, 'null'::jsonb)) <> 'object' or length(p_raw::text) > 16384 then
        raise exception 'the result must be a json object under 16 KiB' using errcode = 'RD400', hint = 'raw_invalid';
    end if;
    insert into payments.status_results(trans_id, conversation_id, raw)
    values (p_trans_id, left(p_conversation_id, 80), p_raw)
    on conflict (trans_id, conversation_id) do update set raw = excluded.raw, received_at = now()
    returning id into v_id;
    return v_id;
end $$;
