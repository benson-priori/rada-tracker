-- core.display_text: text a payer or a device typed, made safe for a staff member to read.
-- Callers: procedures only (the staff reads that show payer-typed text: billing.receipt_row, billing.mpesa_day).
-- Parameters: p_text.
-- Raises: nothing; null for null.
-- Invariants: each control, bidi, zero-width, soft hyphen or tag character becomes its visible code, <U+202E> or
-- <U+E0041>, so a right-to-left override cannot make one account number display as another. The stored value is
-- never changed: the raw text is evidence. The class is core.text_unsafe, the one billing.text_ok refuses.
create or replace function core.display_text(p_text text)
returns text
language sql immutable
set search_path = pg_catalog
as $$
    select case
        when p_text !~ k.unsafe then p_text
        else (select string_agg(case when c !~ k.unsafe then c
                                     else '<U+' || upper(lpad(to_hex(ascii(c)), greatest(4, length(to_hex(ascii(c)))),
                                                              '0')) || '>' end,
                                '' order by n)
              from regexp_split_to_table(p_text, '') with ordinality as s(c, n))
    end
    from (select core.text_unsafe() as unsafe) k;
$$;
