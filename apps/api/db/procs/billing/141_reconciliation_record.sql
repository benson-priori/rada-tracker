-- billing.reconciliation_record: record finance's daily check of the M-Pesa money against the paybill statement
-- (section 5.9).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_day (today or up to 366 days ago), p_statement_receipts (0..1,000,000 lines),
-- p_statement_amount_cents (0..100,000,000,000), p_note (up to 500 characters of plain text, or null).
-- Raises: RD403 from identity.assert_staff; RD400 day_invalid, amount_invalid, note_invalid.
-- Invariants: Rada's side is computed here from billing.mpesa_day, never taken as input, so a record cannot claim a
-- day balanced that did not. A day may be recorded again for a corrected statement: every record is kept and the
-- newest stands. Returns both sides and the statement less Rada. Audited.
create or replace function billing.reconciliation_record(p_actor uuid, p_day date, p_statement_receipts integer,
                                                         p_statement_amount_cents bigint, p_note text)
returns billing.reconciliation_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_note text := nullif(btrim(p_note), '');
    v_today date;
    v_receipts integer;
    v_amount bigint;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    v_today := billing.day_of(now());
    if p_day is null or p_day > v_today or p_day < v_today - 366 then
        raise exception 'the day is today or up to 366 days ago' using errcode = 'RD400', hint = 'day_invalid';
    end if;
    if p_statement_receipts is null or p_statement_receipts not between 0 and 1000000
       or p_statement_amount_cents is null or p_statement_amount_cents not between 0 and 100000000000 then
        raise exception 'the statement''s count is 0..1000000 and its amount 0..100000000000 cents'
            using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    if v_note is not null and not billing.text_ok(v_note, 500) then
        raise exception 'a note is up to 500 characters of plain text' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    select count(*)::integer, coalesce(sum(d.amount_cents), 0)::bigint into v_receipts, v_amount
    from billing.mpesa_day(p_day) d;
    insert into billing.reconciliations(day, receipts, amount_cents, statement_receipts, statement_amount_cents,
                                        by_user, note)
    values (p_day, v_receipts, v_amount, p_statement_receipts, p_statement_amount_cents, p_actor, v_note);
    perform audit.record(p_actor, null, 'billing.reconciliation_recorded',
                         jsonb_build_object('day', p_day, 'receipts', v_receipts, 'amount_cents', v_amount,
                                            'statement_receipts', p_statement_receipts,
                                            'statement_amount_cents', p_statement_amount_cents));
    return (p_day, v_receipts, v_amount, p_statement_receipts, p_statement_amount_cents,
            p_statement_receipts - v_receipts, p_statement_amount_cents - v_amount)::billing.reconciliation_t;
end $$;
