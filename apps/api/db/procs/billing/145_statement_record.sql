-- billing.statement_record: store one page of a paybill's statement, as pulled (section 5.2).
-- Callers: rada_worker, for each page of each range billing.pull_window gives, then billing.job_verify_receipts.
-- Parameters: p_shortcode (the paybill pulled); p_lines (a JSON array of at most 1,000
-- {trans_id, amount_cents, trx_at, bill_ref, kind}: trans_id 6..32 upper-case letters or digits, amount_cents a whole
-- number of cents, trx_at ISO 8601 with its offset, bill_ref at most 40 characters, kind the lowercased type).
-- Raises: RD404 shortcode_not_found (not a listed paybill); RD400 lines_invalid (anything else that is not such an
-- array, or a trx_at more than 7 days from now(), by payments.trans_time_plausible).
-- Returns: stored (new lines), seen (lines already stored as they are) and conflicting (lines that disagree with the
-- stored line of their TransID, in any field or paybill).
-- Invariants: the whole page is checked before anything is written, so a bad page stores nothing. A line is stored
-- once, on conflict do nothing, so a repeat or a second worker stores nothing twice; within a page the first copy of
-- a TransID wins. A disagreeing line sets the stored line's conflict_at, once, and never overwrites it. Then each
-- line of the page still without its collection payment takes it, once the payment exists. Every step reads the
-- page's own lines by TransID, so a call costs the same however long the statement grows.
create or replace function billing.statement_record(p_shortcode text, p_lines jsonb)
returns table(stored integer, seen integer, conflicting integer)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_lines integer;
    v_stored integer;
    v_conflicting integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if not exists (select 1 from core.collection_shortcodes c
                   where c.shortcode = p_shortcode and c.kind = 'paybill') then
        raise exception 'no such paybill' using errcode = 'RD404', hint = 'shortcode_not_found';
    end if;
    if jsonb_typeof(p_lines) is distinct from 'array' or jsonb_array_length(p_lines) > 1000 then
        raise exception 'the lines are an array of at most 1000' using errcode = 'RD400', hint = 'lines_invalid';
    end if;
    if exists (
           select 1 from jsonb_array_elements(p_lines) e
           where jsonb_typeof(e) <> 'object'
              or jsonb_typeof(e -> 'trans_id') is distinct from 'string'
              or jsonb_typeof(e -> 'amount_cents') is distinct from 'number'
              or jsonb_typeof(e -> 'trx_at') is distinct from 'string'
              or jsonb_typeof(e -> 'bill_ref') is distinct from 'string'
              or jsonb_typeof(e -> 'kind') is distinct from 'string'
              or (e ->> 'trans_id') !~ '^[A-Z0-9]{6,32}$'
              or (e ->> 'amount_cents') !~ '^(0|[1-9][0-9]{0,13})$'
              or char_length(e ->> 'bill_ref') > 40
              or (e ->> 'kind') !~ '^[a-z0-9 _-]{1,40}$'
              or case when (e ->> 'trx_at') ~ ('^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}'
                                               '(\.[0-9]{1,6})?(Z|[+-][0-9]{2}(:?[0-9]{2})?)$')
                           and pg_input_is_valid(e ->> 'trx_at', 'timestamptz')
                      then not payments.trans_time_plausible((e ->> 'trx_at')::timestamptz, now())
                      else true end) then
        raise exception 'each line is {trans_id, amount_cents, trx_at, bill_ref, kind} as pulled'
            using errcode = 'RD400', hint = 'lines_invalid';
    end if;
    v_lines := jsonb_array_length(p_lines);

    insert into billing.statement_lines(trans_id, shortcode, amount_cents, trx_at, bill_ref, kind)
    select distinct on (l.trans_id) l.trans_id, p_shortcode, l.amount_cents, l.trx_at, l.bill_ref, l.kind
    from rows from (jsonb_to_recordset(p_lines)
                    as (trans_id text, amount_cents bigint, trx_at timestamptz, bill_ref text, kind text))
         with ordinality l(trans_id, amount_cents, trx_at, bill_ref, kind, o)
    order by l.trans_id, l.o
    on conflict (trans_id) do nothing;
    get diagnostics v_stored = row_count;

    with disagree as (
        select l.trans_id
        from jsonb_to_recordset(p_lines)
             l(trans_id text, amount_cents bigint, trx_at timestamptz, bill_ref text, kind text)
        join billing.statement_lines sl on sl.trans_id = l.trans_id
        where (sl.shortcode, sl.amount_cents, sl.trx_at, sl.bill_ref, sl.kind)
              is distinct from (p_shortcode, l.amount_cents, l.trx_at, l.bill_ref, l.kind)),
    marked as (
        update billing.statement_lines sl set conflict_at = now()
        where sl.conflict_at is null and sl.trans_id in (select d.trans_id from disagree d))
    select count(*)::integer into v_conflicting from disagree;

    update billing.statement_lines sl set payment_id = p.id
    from jsonb_to_recordset(p_lines) l(trans_id text), payments.payments p
    where sl.trans_id = l.trans_id and sl.payment_id is null and sl.shortcode = p_shortcode
      and p.trans_id = sl.trans_id and p.state in ('collection', 'reversed');

    return query select v_stored, v_lines - v_stored - v_conflicting, v_conflicting;
end $$;
