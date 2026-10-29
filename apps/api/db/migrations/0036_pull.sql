-- Pull Transactions (section 5.2): Rada's own copy of its paybills' statements, read on Rada's authenticated call
-- to Safaricom, and the evidence that verifies an M-Pesa receipt.

-- One line of a paybill's statement per TransID, as it was first pulled. A later pull that disagrees sets conflict_at
-- and never overwrites, so the first evidence stays. payment_id is the collection payment with the same TransID, set
-- once it is seen, so statement_unmatched_1h reads only the lines still waiting for theirs. No phone number or name is
-- kept. Platform rows with no tenant, read and written only through billing's procedures.
create table billing.statement_lines(
    trans_id text primary key check (trans_id ~ '^[A-Z0-9]{6,32}$'),
    shortcode text not null references core.collection_shortcodes(shortcode),
    amount_cents bigint not null check (amount_cents between 0 and 99999999999999),
    trx_at timestamptz not null,
    bill_ref text not null check (char_length(bill_ref) <= 40),
    kind text not null check (kind ~ '^[a-z0-9 _-]{1,40}$'),
    pulled_at timestamptz not null default now(),
    conflict_at timestamptz,
    payment_id uuid references payments.payments(id),
    check (conflict_at is null or conflict_at >= pulled_at)
);
create index statement_lines_by_time on billing.statement_lines(trx_at);
create index statement_lines_unmatched on billing.statement_lines(pulled_at) where payment_id is null;
create index statement_lines_conflict on billing.statement_lines(conflict_at) where conflict_at is not null;

-- What a statement line never loses: everything as first pulled. conflict_at and payment_id are each set once.
create function billing.statement_line_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' then
        raise exception 'a statement line is never deleted' using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.trans_id <> old.trans_id or new.shortcode <> old.shortcode or new.amount_cents <> old.amount_cents
       or new.trx_at <> old.trx_at or new.bill_ref <> old.bill_ref or new.kind <> old.kind
       or new.pulled_at <> old.pulled_at
       or (old.conflict_at is not null and new.conflict_at is distinct from old.conflict_at)
       or (old.payment_id is not null and new.payment_id is distinct from old.payment_id) then
        raise exception 'a statement line keeps what was first pulled'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger statement_lines_guard before update or delete on billing.statement_lines
    for each row execute function billing.statement_line_guard();
create trigger statement_lines_no_truncate before truncate on billing.statement_lines
    for each statement execute function billing.statement_line_guard();

-- How far each paybill's statement is stored whole: every page of a range ending at through_at was recorded. Written
-- only by billing.statement_pulled after a range's last page, and only forward, so the next range starts from it
-- whatever order the provider gave the pages in, and a failed pull leaves it where it was.
create table billing.statement_pulls(
    shortcode text primary key references core.collection_shortcodes(shortcode),
    through_at timestamptz not null
);

-- The mark only moves forward, and is never deleted.
create function billing.statement_pull_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' then
        raise exception 'a pull mark is never deleted' using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.shortcode <> old.shortcode or new.through_at < old.through_at then
        raise exception 'a pull mark only moves forward' using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger statement_pulls_guard before update or delete on billing.statement_pulls
    for each row execute function billing.statement_pull_guard();
create trigger statement_pulls_no_truncate before truncate on billing.statement_pulls
    for each statement execute function billing.statement_pull_guard();

-- statement_pull_late_30m reads when verification was last switched back on, so the switch itself never pages.
create index audit_log_verify_set on audit.log(at) where what = 'billing.verify_mpesa_set';

-- The verify job sets an account aside as the other two jobs do.
alter table billing.account_errors drop constraint account_errors_job_check,
    add constraint account_errors_job_check check (job in ('issue', 'remind', 'verify'));

-- Pull compares a receipt's paybill with its line's, so a collection always names the paybill it was paid to. Both
-- doors that make one already do: the confirmation's shortcode is a listed one, and so is collection_record's.
alter table payments.payments
    add constraint payments_collection_has_shortcode check (state <> 'collection' or shortcode is not null);

-- Why Pull failed a receipt, kept on it so a staff verification is decided from the row, never from staff's word.
-- Every unverified_failed hold says why.
alter table billing.receipts
    add column unverified_why text
        check (unverified_why in ('mismatch', 'reference', 'conflict', 'not_a_payment', 'no_line')),
    add constraint receipts_failed_why
        check (hold_reason is distinct from 'unverified_failed' or unverified_why is not null);

-- The why is written only by the update that fails an unverified receipt, and never changed or cleared after.
create function billing.receipt_why_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if (tg_op = 'INSERT' and new.unverified_why is null)
       or (tg_op = 'UPDATE' and (new.unverified_why is not distinct from old.unverified_why
                                 or (old.unverified_why is null and old.state = 'unverified' and new.state = 'held'
                                     and new.hold_reason = 'unverified_failed'))) then
        return new;
    end if;
    raise exception 'a receipt keeps why Pull failed it' using errcode = 'RD403', hint = 'billing_immutable';
end $$;
create trigger receipts_why_guard before insert or update of unverified_why on billing.receipts
    for each row execute function billing.receipt_why_guard();

-- receipt_off_over_ceiling_7d reads the M-Pesa money believed without the statement for more than a confirmation can
-- claim (the adapter's default ceiling): only a staff entry can be that large, and only the statement proves it.
create index receipts_off_over_ceiling on billing.receipts(verified_at)
    where verified_by = 'off' and amount_cents > 50000000;

-- An action's floor: the fewest other people a request of it needs, whatever its rule says. It is fixed with the
-- action, so no rule change, by one person or two, lowers it.
alter table billing.approval_actions
    add column min_needed smallint not null default 0 check (min_needed between 0 and 3);

create or replace function billing.approval_action_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE'
       or (new.key, new.moves_money, new.permission, new.ends_run, new.min_needed)
          is distinct from (old.key, old.moves_money, old.permission, old.ends_run, old.min_needed) then
        raise exception 'an approvable action is never deleted and keeps its key, money, permission, run and floor'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;

-- Staff verify a receipt Pull failed only as two people (section 5.7): the floor holds whatever the rule, and the
-- rule starts as the other money actions' does. Verified, the receipt's money is applied to invoices, so it moves
-- money, and it ends the run on receipt:<id> as the other receipt actions do.
insert into billing.approval_actions(key, label, moves_money, permission, ends_run, min_needed)
values ('receipt_verify', 'Verify an M-Pesa receipt from the statement', true, 'customer_billing_edit', true, 1);
insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay)
values ('receipt_verify', true, billing.origin(), 1, 250000, interval '1 day');

-- A receipt staff verified was failed by Pull for want of a line, or for its account text: never for a statement
-- that disagrees with it.
alter table billing.receipts drop constraint receipts_verified_by_check,
    add constraint receipts_verified_by_check check (verified_by in ('pull', 'status', 'off', 'staff')),
    add constraint receipts_staff_verified_why
        check (verified_by is distinct from 'staff' or unverified_why in ('no_line', 'reference'));
