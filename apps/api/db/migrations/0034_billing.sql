-- Billing: what each tenant owes and why. Packages, their terms, per-tenant prices and subscriptions are staff data
-- keyed by the instant they start, so a period reads them as at its own start and the past never changes. Each
-- tenant's periods run end to end from its account. An invoice is issued at a period's start, or at a mark inside a
-- long period, and its lines say which vehicle pays for which stretch. Every staff movement of money goes through one
-- approval engine whose rules are data. Money in (receipts, allocations, refunds) follows in this migration.
create extension if not exists btree_gist;

-- Nairobi days. Every billing rule counts in them. Nairobi keeps no daylight saving, so a day d is always
-- [day_start(d), day_start(d + 1)), 24 hours long.
create function billing.day_of(p_at timestamptz) returns date
language sql immutable parallel safe
set search_path = pg_catalog
as $$ select (p_at at time zone 'Africa/Nairobi')::date $$;

create function billing.day_start(p_day date) returns timestamptz
language sql immutable parallel safe
set search_path = pg_catalog
as $$ select p_day::timestamp at time zone 'Africa/Nairobi' $$;

-- The Damm check digit of an account number. The digit to append to a string is damm_digit of it, and a whole number
-- checks when its damm_digit is 0. The adapters' copy uses the same table, pinned by shared vectors. Anything but 1 to
-- 40 ASCII digits has no digit.
create function billing.damm_digit(p_digits text) returns smallint
language plpgsql immutable strict parallel safe
set search_path = pg_catalog
as $$
declare
    t constant smallint[] := '{0,3,1,7,5,9,8,6,4,2, 7,0,9,2,1,5,4,8,6,3, 4,2,0,6,8,7,1,3,5,9,
                               1,7,5,0,9,8,3,4,2,6, 6,1,2,3,0,4,5,9,7,8, 3,6,7,4,2,0,9,5,8,1,
                               5,8,6,9,7,2,0,1,3,4, 8,9,4,5,3,6,2,0,1,7, 9,4,3,8,6,1,7,2,0,5,
                               2,5,8,1,4,3,6,7,9,0}';
    i smallint := 0;
    k integer;
begin
    if p_digits !~ '^[0-9]{1,40}$' then
        return null;
    end if;
    for k in 1 .. char_length(p_digits) loop
        i := t[i * 10 + ascii(substr(p_digits, k, 1)) - 47];
    end loop;
    return i;
end $$;

create function billing.damm_ok(p_ref text) returns boolean
language sql immutable parallel safe
set search_path = pg_catalog
as $$ select coalesce(p_ref ~ '^[0-9]{2,40}$' and billing.damm_digit(p_ref) = 0, false) $$;

-- The characters no one should be shown unmarked, as a regular-expression class: control, format, bidi, zero-width,
-- soft hyphen and tag characters. billing.text_ok refuses them in staff-typed text, and core.display_text marks them
-- in payer-typed text, so both read this one list.
create function core.text_unsafe() returns text
language sql immutable parallel safe
set search_path = pg_catalog
as $$
    select '[\x01-\x1f\x7f-\x9f\xad\x061c\x180e\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff\xfff9-\xfffb\xe0000-\xe007f]'
$$;

-- Staff-typed text that reaches the panel and statements: bounded, with something besides spaces, and free of the
-- unsafe characters.
create function billing.text_ok(p_text text, p_max integer) returns boolean
language sql immutable parallel safe
set search_path = pg_catalog
as $$
    select char_length(p_text) between 1 and p_max
       and p_text ~ '[^[:space:]\xa0\x1680\x2000-\x200a\x202f\x205f\x3000]'
       and p_text !~ core.text_unsafe()
$$;

-- The reminder steps, in days relative to the due date: one to eight, strictly increasing, from 31 before (a due date
-- is at most 31 days after its boundary, so an earlier step could never fall after issue) to 90 after.
create function billing.reminder_days_ok(p_days integer[]) returns boolean
language sql immutable parallel safe
set search_path = pg_catalog
as $$
    select cardinality(p_days) between 1 and 8
       and array_ndims(p_days) = 1
       and not exists (select 1 from unnest(p_days) d(v) where v is null or v not between -31 and 90)
       and p_days = array(select distinct v from unnest(p_days) d(v) order by v)
$$;

create function billing.append_only() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    raise exception '%.% is append-only', tg_table_schema, tg_table_name
        using errcode = 'RD403', hint = 'billing_immutable';
end $$;

-- A rule or term row is written now, whatever its writer says, so "never starts before it was written" holds.
create function billing.stamp_set_at() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    new.set_at := now();
    return new;
end $$;

-- Where the seed's terms and rules start: before billing can start, and the only start a row with no author may have.
create function billing.origin() returns timestamptz
language sql immutable parallel safe
set search_path = pg_catalog
as $$ select timestamptz '2026-01-01 00:00+03' $$;

-- Each tenant's status from an instant, so billing can ask what it was at a period's start however late the run is.
-- A trigger on tenancy.tenants appends a row when a tenant is created and at every status change, whichever path
-- makes it. The backfill gives every tenant its current status from its creation, the only history there is. It runs
-- before row level security is forced, which would hide every row from the migration.
create table tenancy.tenant_status_log(
    tenant_id uuid not null references tenancy.tenants(id),
    from_at timestamptz not null,
    status text not null check (status in ('active', 'suspended', 'closed')),
    primary key (tenant_id, from_at)
);
insert into tenancy.tenant_status_log(tenant_id, from_at, status)
select t.id, t.created_at, t.status from tenancy.tenants t;
alter table tenancy.tenant_status_log enable row level security;
alter table tenancy.tenant_status_log force row level security;
create trigger tenant_status_log_append_only before update or delete on tenancy.tenant_status_log
    for each row execute function billing.append_only();
create trigger tenant_status_log_no_truncate before truncate on tenancy.tenant_status_log
    for each statement execute function billing.append_only();

-- The row is the tenant's own, derived from the change itself, so the trigger switches row level security's bypass on
-- for its one insert and restores the caller's setting at once. A failed insert aborts the statement, whose rollback
-- restores the setting too.
create function tenancy.tenant_status_logged() returns trigger language plpgsql
set search_path = pg_catalog as $$
declare
    v_bypass constant text := current_setting('app.bypass_rls', true);
begin
    if tg_op = 'UPDATE' and new.status is not distinct from old.status then
        return null;
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    insert into tenancy.tenant_status_log(tenant_id, from_at, status)
    values (new.id, case when tg_op = 'INSERT' then new.created_at else clock_timestamp() end, new.status);
    perform set_config('app.bypass_rls', coalesce(v_bypass, ''), true);
    return null;
end $$;
create trigger tenants_status_logged after insert or update of status on tenancy.tenants
    for each row execute function tenancy.tenant_status_logged();

-- The feature keys a package can switch on. A key is never removed, so a gate naming an unknown key fails in a test
-- instead of quietly answering no.
create table billing.features(
    key text primary key check (key ~ '^[a-z][a-z0-9_]{1,30}$'),
    description text not null check (billing.text_ok(description, 200))
);
create trigger features_append_only before update or delete on billing.features
    for each row execute function billing.append_only();
create trigger features_no_truncate before truncate on billing.features
    for each statement execute function billing.append_only();

-- The packages staff define. A package is never deleted, and keeps its code and its rank, which says what is an
-- upgrade, so a pending choice never changes direction. sort_order is for display only. Basic and Standard always stay
-- active: Basic is what a paused tenant falls back to, and Standard is the trial's default.
create table billing.packages(
    code text primary key check (code ~ '^[a-z][a-z0-9_]{1,30}$'),
    name text not null check (billing.text_ok(name, 60)),
    rank integer not null unique check (rank between 1 and 99),
    sort_order integer not null check (sort_order between 1 and 999),
    active boolean not null default true,
    version integer not null default 1 check (version >= 1),
    check (active or code not in ('basic', 'standard'))
);

create function billing.package_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' or new.code <> old.code or new.rank <> old.rank then
        raise exception 'a package is never deleted and keeps its code and rank'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger packages_guard before update or delete on billing.packages
    for each row execute function billing.package_guard();
create trigger packages_no_truncate before truncate on billing.packages
    for each statement execute function billing.append_only();

-- A package's price per vehicle per period, its period length and its due days, from an instant. A staff row never
-- starts before it was written, so no running period changes; the seed rows (no set_by) start at the origin.
create table billing.package_terms(
    package_code text not null references billing.packages(code),
    from_at timestamptz not null,
    price_cents integer not null check (price_cents between 0 and 10000000),
    period_days integer not null check (period_days between 1 and 366),
    due_days integer not null,
    set_by uuid references identity.users(id),
    set_at timestamptz not null default now(),
    primary key (package_code, from_at),
    check (due_days between 0 and least(period_days, 31)),
    check ((set_by is null and from_at = billing.origin()) or (set_by is not null and from_at >= set_at))
);
create trigger package_terms_stamp before insert on billing.package_terms
    for each row execute function billing.stamp_set_at();
create trigger package_terms_append_only before update or delete on billing.package_terms
    for each row execute function billing.append_only();
create trigger package_terms_no_truncate before truncate on billing.package_terms
    for each statement execute function billing.append_only();

-- Which keys a package has. A change applies to every period that starts after it; a running period keeps the keys
-- it started with.
create table billing.package_features(
    package_code text not null references billing.packages(code),
    feature text not null references billing.features(key),
    primary key (package_code, feature)
);

-- The enforcement numbers, one row. They apply when an action is taken, never to an issued invoice. issue_settle
-- stays above the statement and idle-in-transaction timeouts, so a change begun before a midnight has committed
-- before that midnight's period is decided. Once billing has started, its start never moves.
create table billing.settings(
    id boolean primary key default true check (id),
    trial_days integer not null default 30 check (trial_days between 0 and 90),
    reminder_days integer[] not null default '{-2,0,3,7}' check (billing.reminder_days_ok(reminder_days)),
    pause_after_days integer not null default 14 check (pause_after_days between 1 and 90),
    reminder_at time not null default '08:00',
    mark_days integer not null default 30 check (mark_days between 7 and 31),
    flag_bound_cents bigint not null default 250000 check (flag_bound_cents between 1 and 10000000000),
    issue_settle interval not null default '15 minutes'
        check (issue_settle between interval '6 minutes' and interval '1 hour'),
    new_lookback_days integer not null default 60 check (new_lookback_days between 30 and 366),
    verify_mpesa boolean not null default true,
    billing_from timestamptz,
    version integer not null default 1 check (version >= 1)
);

create function billing.settings_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' then
        raise exception 'billing.settings keeps its one row' using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.billing_from is not distinct from old.billing_from then
        return new;
    end if;
    if old.billing_from is not null and old.billing_from <= now() + old.issue_settle then
        raise exception 'billing has started, so its start never moves' using errcode = 'RD409', hint = 'billing_started';
    end if;
    if new.billing_from < now() + new.issue_settle then
        raise exception 'billing starts at least issue_settle ahead' using errcode = 'RD400', hint = 'from_invalid';
    end if;
    return new;
end $$;
create trigger settings_guard before update or delete on billing.settings
    for each row execute function billing.settings_guard();
create trigger settings_no_truncate before truncate on billing.settings
    for each statement execute function billing.append_only();

-- One per billed tenant, opened once and never deleted, so unlinking every vehicle never restarts a trial. The account
-- number is random, six digits with a nonzero first and a Damm check digit last, so a mistyped one names nobody.
-- next_starts_on is where the next period starts: the tail period's end, or the first anchor before any period.
-- block_from is the start of the tail billable period's current block, and next_mark_on its next mark; both are null
-- unless the tail is billable. next_action_at is when the reminders job next has something to do for the account.
create table billing.accounts(
    tenant_id uuid primary key references tenancy.tenants(id),
    account_no text not null unique check (account_no ~ '^[1-9][0-9]{5}$' and billing.damm_ok(account_no)),
    opened_at timestamptz not null default now(),
    next_starts_on date not null,
    next_mark_on date,
    block_from date,
    restricted_since timestamptz,
    restricted_for uuid,
    next_action_at timestamptz,
    version integer not null default 1 check (version >= 1),
    check (block_from is null or block_from < next_starts_on),
    check (next_mark_on is null
           or (block_from is not null and next_mark_on > block_from and next_mark_on < next_starts_on)),
    check ((restricted_since is null) = (restricted_for is null))
);
create index accounts_due on billing.accounts((coalesce(next_mark_on, next_starts_on)), tenant_id);
create index accounts_next_action on billing.accounts(next_action_at, tenant_id) where next_action_at is not null;
alter table billing.accounts enable row level security;
alter table billing.accounts force row level security;

-- An account keeps its tenant, number and opening. Its next start is always where its last period ends.
create function billing.account_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' or new.tenant_id <> old.tenant_id or new.account_no <> old.account_no
       or new.opened_at <> old.opened_at then
        raise exception 'an account is never deleted and keeps its tenant, number and opening'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.next_starts_on <> old.next_starts_on
       and new.next_starts_on is distinct from (select max(p.ends_on) from billing.periods p
                                                where p.tenant_id = new.tenant_id) then
        raise exception 'an account''s next start is where its last period ends'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger accounts_guard before update or delete on billing.accounts
    for each row execute function billing.account_guard();
create trigger accounts_no_truncate before truncate on billing.accounts
    for each statement execute function billing.append_only();

-- Accounts a billing job could not process. The account is set aside with its error and retried after a growing
-- wait, so it never fails the rest of its page or takes a page slot on every pass. Both jobs skip the account while
-- either job's row waits for its retry_at, and a job's row goes once that job processes the account. One row per job,
-- so neither job's failure hides the other's. Only the code and the hint are kept, because a message can quote the
-- data.
create table billing.account_errors(
    tenant_id uuid not null references billing.accounts(tenant_id),
    job text not null check (job in ('issue', 'remind')),
    sqlstate text not null check (sqlstate ~ '^[0-9A-Z]{5}$'),
    hint text check (char_length(hint) <= 200),
    attempts integer not null default 1 check (attempts between 1 and 1000000),
    first_at timestamptz not null default now(),
    last_at timestamptz not null default now(),
    retry_at timestamptz not null,
    primary key (tenant_id, job),
    check (last_at >= first_at and retry_at >= last_at)
);
alter table billing.account_errors enable row level security;
alter table billing.account_errors force row level security;

-- Each tenant's periods, end to end: a period runs from 00:00 Nairobi on starts_on to 00:00 on ends_on. A billable one
-- freezes, at its start, the package, the unit price, the due days, its length, its mark length and the package's
-- keys, so nothing later reads them again. A period is inserted only at its account's next start, and the exclusion
-- refuses any overlap, so the chain has no gap and no overlap. Rows never change, with two exceptions, each only on
-- the tail: a skip grows while it lasts, and a billable period is cut once, back to one of its own marks, by an
-- upgrade.
create table billing.periods(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references billing.accounts(tenant_id),
    starts_on date not null,
    ends_on date not null,
    kind text not null check (kind in ('trial', 'billable', 'skipped')),
    package_code text references billing.packages(code),
    unit_price_cents integer check (unit_price_cents between 0 and 10000000),
    due_days integer,
    period_days integer check (period_days between 1 and 366),
    mark_days integer check (mark_days between 7 and 31),
    features text[],
    cut_reason text check (cut_reason = 'upgrade'),
    skip_reason text check (skip_reason in ('tenant_suspended', 'tenant_closed')),
    decided_at timestamptz not null default now(),
    unique (tenant_id, starts_on),
    unique (tenant_id, ends_on),
    unique (id, tenant_id),
    check (ends_on > starts_on),
    check (case when kind = 'billable'
                then num_nulls(package_code, unit_price_cents, due_days, period_days, mark_days, features) = 0
                else num_nonnulls(package_code, unit_price_cents, due_days, period_days, mark_days, features) = 0 end),
    check (due_days between 0 and least(period_days, 31)),
    check ((kind = 'skipped') = (skip_reason is not null)),
    check (kind <> 'billable' or cut_reason is not null or ends_on - starts_on = period_days),
    check (cut_reason is null
           or ((ends_on - starts_on) % mark_days = 0 and ends_on - starts_on + mark_days <= period_days)),
    exclude using gist (tenant_id with =, daterange(starts_on, ends_on) with &&)
);
alter table billing.periods enable row level security;
alter table billing.periods force row level security;

create function billing.period_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
declare
    v_next date;
begin
    if tg_op = 'DELETE' then
        raise exception 'a period is never deleted' using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    select a.next_starts_on into v_next from billing.accounts a where a.tenant_id = new.tenant_id;
    if tg_op = 'INSERT' then
        if v_next is distinct from new.starts_on then
            raise exception 'a period starts at its account''s next start'
                using errcode = 'RD403', hint = 'billing_immutable';
        end if;
        return new;
    end if;
    if (new.id, new.tenant_id, new.starts_on, new.kind, new.package_code, new.unit_price_cents, new.due_days,
        new.period_days, new.mark_days, new.features, new.skip_reason, new.decided_at)
       is distinct from (old.id, old.tenant_id, old.starts_on, old.kind, old.package_code, old.unit_price_cents,
                         old.due_days, old.period_days, old.mark_days, old.features, old.skip_reason, old.decided_at)
       or old.cut_reason is not null or v_next is distinct from old.ends_on
       or not ((old.kind = 'skipped' and new.ends_on > old.ends_on and new.cut_reason is null)
               or (old.kind = 'billable' and new.ends_on < old.ends_on
                   and new.cut_reason is not distinct from 'upgrade')) then
        raise exception 'a period changes only as a growing skip or one upgrade cut, on the tail'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger periods_guard before insert or update or delete on billing.periods
    for each row execute function billing.period_guard();
create trigger periods_no_truncate before truncate on billing.periods
    for each statement execute function billing.append_only();

-- The package each tenant chose, from an instant. A period bills the newest choice made by its 00:00. kind and
-- applies_on are the promise made at the choice, frozen: an upgrade cuts the tail at the mark applies_on, and any
-- other choice waits for the next period start (or holds at once in a trial or before the first period).
create table billing.subscriptions(
    tenant_id uuid not null references tenancy.tenants(id),
    from_at timestamptz not null,
    package_code text not null references billing.packages(code),
    kind text not null check (kind in ('upgrade', 'other')),
    applies_on date not null,
    set_by uuid not null references identity.users(id),
    set_at timestamptz not null default now(),
    primary key (tenant_id, from_at),
    check (from_at >= set_at),
    check (applies_on >= billing.day_of(from_at))
);
alter table billing.subscriptions enable row level security;
alter table billing.subscriptions force row level security;
create trigger subscriptions_stamp before insert on billing.subscriptions
    for each row execute function billing.stamp_set_at();
create trigger subscriptions_append_only before update or delete on billing.subscriptions
    for each row execute function billing.append_only();
create trigger subscriptions_no_truncate before truncate on billing.subscriptions
    for each statement execute function billing.append_only();

-- A staff price for one tenant on one package, from an instant. A null price clears the override, so the package's
-- own price applies again from that instant.
create table billing.tenant_prices(
    tenant_id uuid not null references tenancy.tenants(id),
    package_code text not null references billing.packages(code),
    from_at timestamptz not null,
    price_cents integer check (price_cents between 0 and 10000000),
    reason text not null check (billing.text_ok(reason, 200)),
    set_by uuid not null references identity.users(id),
    set_at timestamptz not null default now(),
    primary key (tenant_id, package_code, from_at),
    check (from_at >= set_at)
);
alter table billing.tenant_prices enable row level security;
alter table billing.tenant_prices force row level security;
create trigger tenant_prices_stamp before insert on billing.tenant_prices
    for each row execute function billing.stamp_set_at();
create trigger tenant_prices_append_only before update or delete on billing.tenant_prices
    for each row execute function billing.append_only();
create trigger tenant_prices_no_truncate before truncate on billing.tenant_prices
    for each statement execute function billing.append_only();

-- One invoice per boundary with lines: a period's start, or a mark inside it. It is inserted when it is issued, with
-- its total, and afterwards only its payment state, due date and reminders move. clock_on is the day the overdue
-- steps and the pause count from: the due date, or the issue day when the invoice was issued after it. The number is
-- shown in the app only, never sent by SMS, because it is phone-shaped. reminded_step is the day offset of the last
-- reminder sent, or -32, before any step, until one is. last_extended_at is stamped by the guard whenever the due date
-- moves, which only invoice_extend does, so the detective check reads it and nobody can set it.
create sequence billing.invoice_numbers as bigint;
create table billing.invoices(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    period_id uuid not null,
    boundary_on date not null,
    number text not null unique check (number ~ '^RD-[0-9]{4}-[0-9]{6,12}$'),
    status text not null default 'open' check (status in ('open', 'paid')),
    issued_at timestamptz not null default now(),
    due_on date not null,
    clock_on date generated always as (greatest(due_on, billing.day_of(issued_at))) stored,
    total_cents bigint not null check (total_cents between 1 and 10000000000),
    credited_cents bigint not null default 0 check (credited_cents >= 0),
    paid_cents bigint not null default 0 check (paid_cents >= 0),
    reminded_step integer not null default -32 check (reminded_step between -32 and 90),
    last_extended_at timestamptz,
    version integer not null default 1 check (version >= 1),
    unique (tenant_id, boundary_on),
    unique (id, tenant_id),
    foreign key (period_id, tenant_id) references billing.periods(id, tenant_id),
    check (due_on >= boundary_on),
    check (credited_cents + paid_cents <= total_cents),
    check ((status = 'paid') = (credited_cents + paid_cents = total_cents))
);
create index invoices_open on billing.invoices(tenant_id, boundary_on) where status = 'open';
create index invoices_extended on billing.invoices(last_extended_at) where last_extended_at is not null;
alter table billing.invoices enable row level security;
alter table billing.invoices force row level security;

create function billing.invoice_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op = 'INSERT' then
        new.last_extended_at := null;
        return new;
    end if;
    if tg_op <> 'UPDATE'
       or (new.id, new.tenant_id, new.period_id, new.boundary_on, new.number, new.issued_at, new.total_cents)
          is distinct from (old.id, old.tenant_id, old.period_id, old.boundary_on, old.number, old.issued_at,
                            old.total_cents) then
        raise exception 'an issued invoice keeps its period, number, issue and total'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.due_on < old.due_on or new.reminded_step < old.reminded_step then
        raise exception 'a due date only moves later, and reminders only forward'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    new.last_extended_at := case when new.due_on > old.due_on then now() else old.last_extended_at end;
    return new;
end $$;
create trigger invoices_guard before insert or update or delete on billing.invoices
    for each row execute function billing.invoice_guard();
create trigger invoices_no_truncate before truncate on billing.invoices
    for each statement execute function billing.append_only();

alter table billing.accounts add constraint accounts_restricted_for_fkey
    foreign key (restricted_for, tenant_id) references billing.invoices(id, tenant_id);

-- One line per vehicle per period billed: a vehicle pays for a period at most once, whichever line carries it, and a
-- vehicle billed in a period is covered to its end. advance is the invoice's own period from its start, arrears the
-- period before it, addition a stretch from a mark. A line is written only for a positive amount. Lines never change.
create table billing.invoice_lines(
    invoice_id uuid not null,
    tenant_id uuid not null references tenancy.tenants(id),
    vehicle_id uuid not null references fleet.vehicles(id),
    plate text not null check (char_length(plate) between 1 and 16),
    period_id uuid not null,
    kind text not null check (kind in ('advance', 'arrears', 'addition')),
    package_code text not null references billing.packages(code),
    from_on date not null,
    to_on date not null,
    amount_cents bigint not null check (amount_cents between 1 and 10000000),
    primary key (period_id, vehicle_id),
    foreign key (invoice_id, tenant_id) references billing.invoices(id, tenant_id),
    foreign key (period_id, tenant_id) references billing.periods(id, tenant_id),
    check (to_on > from_on)
);
create index invoice_lines_by_invoice on billing.invoice_lines(invoice_id);
alter table billing.invoice_lines enable row level security;
alter table billing.invoice_lines force row level security;
create trigger invoice_lines_append_only before update or delete on billing.invoice_lines
    for each row execute function billing.append_only();
create trigger invoice_lines_no_truncate before truncate on billing.invoice_lines
    for each statement execute function billing.append_only();

-- Corrections. There is no void: a credit note lowers what is owed. Only the system's note for a period cut by an
-- upgrade has no author, and no person can write that reason.
create table billing.credit_notes(
    id uuid primary key default gen_random_uuid(),
    invoice_id uuid not null,
    tenant_id uuid not null references tenancy.tenants(id),
    amount_cents bigint not null check (amount_cents between 1 and 10000000000),
    reason text not null check (billing.text_ok(reason, 200)),
    created_by uuid references identity.users(id),
    created_at timestamptz not null default now(),
    foreign key (invoice_id, tenant_id) references billing.invoices(id, tenant_id),
    check ((created_by is null) = (reason = 'period_cut'))
);
create index credit_notes_by_invoice on billing.credit_notes(invoice_id);
alter table billing.credit_notes enable row level security;
alter table billing.credit_notes force row level security;
create trigger credit_notes_append_only before update or delete on billing.credit_notes
    for each row execute function billing.append_only();
create trigger credit_notes_no_truncate before truncate on billing.credit_notes
    for each statement execute function billing.append_only();

-- The approval engine. An action is registered once and never deleted. Whether it moves money, which permission its
-- requesters and deciders hold, and whether applying it ends its subject's run of requests that did not apply are
-- fixed with it: the day bound rests on the first, who decides on the second, and the bar on a refused requester on
-- the third. Only the label and the version (moved by each rule applied) change.
create table billing.approval_actions(
    key text primary key check (key ~ '^[a-z][a-z0-9_]{1,30}$'),
    label text not null check (billing.text_ok(label, 80)),
    moves_money boolean not null,
    permission text not null check (permission ~ '^[a-z_]{3,40}$'),
    ends_run boolean not null,
    version integer not null default 1 check (version >= 1),
    unique (key, moves_money)
);

create function billing.approval_action_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE'
       or (new.key, new.moves_money, new.permission, new.ends_run)
          is distinct from (old.key, old.moves_money, old.permission, old.ends_run) then
        raise exception 'an approvable action is never deleted and keeps its key, money, permission and run'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger approval_actions_guard before update or delete on billing.approval_actions
    for each row execute function billing.approval_action_guard();
create trigger approval_actions_no_truncate before truncate on billing.approval_actions
    for each statement execute function billing.append_only();

-- Each action's rule, from an instant. The rule in force at t is the newest written among those begun by t, so a
-- lowering scheduled for later never undoes a raise written after it. The day bound is 0 for an action that moves no
-- money, which the key on (action, moves_money) lets a check enforce. A staff row never starts before it was written.
create table billing.approval_rules(
    action text not null,
    moves_money boolean not null,
    from_at timestamptz not null,
    approvals_needed integer not null check (approvals_needed between 0 and 3),
    above_cents bigint not null check (above_cents between 0 and 10000000000),
    delay interval not null check (delay between interval '0' and interval '7 days'),
    set_by uuid references identity.users(id),
    set_at timestamptz not null default now(),
    primary key (action, from_at),
    foreign key (action, moves_money) references billing.approval_actions(key, moves_money),
    check (moves_money or above_cents = 0),
    check ((set_by is null and from_at = billing.origin()) or (set_by is not null and from_at >= set_at))
);
create trigger approval_rules_stamp before insert on billing.approval_rules
    for each row execute function billing.stamp_set_at();
create trigger approval_rules_append_only before update or delete on billing.approval_rules
    for each row execute function billing.append_only();
create trigger approval_rules_no_truncate before truncate on billing.approval_rules
    for each statement execute function billing.append_only();

-- Every staff movement under a rule, one row each: a movement that applies at once is written applied with needed 0,
-- so the day sum and the solo checks read one table. subject names what the request changes; one request is pending
-- per subject. needed is frozen at request, so a later rule change never releases or strands it. A request ends once,
-- and every end stamps decided_at with the clock, so the ends on one subject keep their order within a transaction.
-- A request moves money exactly when its action does, and then names the amount. It applies only with its approving
-- votes, and is rejected only by a vote.
create table billing.approvals(
    id uuid primary key default gen_random_uuid(),
    action text not null,
    moves_money boolean not null,
    tenant_id uuid references tenancy.tenants(id),
    amount_cents bigint check (amount_cents between 0 and 10000000000),
    subject text not null
        check (subject ~ '^((receipt|invoice):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|rule:[a-z][a-z0-9_]{1,30})$'),
    ref_id uuid,
    payload jsonb not null default '{}' check (jsonb_typeof(payload) = 'object' and octet_length(payload::text) <= 2000),
    requested_by uuid not null references identity.users(id),
    requested_at timestamptz not null default now(),
    needed integer not null check (needed between 0 and 3),
    state text not null default 'pending' check (state in ('pending', 'applied', 'rejected', 'stale', 'withdrawn')),
    stale_reason text check (stale_reason ~ '^[a-z][a-z0-9_]{1,40}$'),
    decided_at timestamptz,
    version integer not null default 1 check (version >= 1),
    foreign key (action, moves_money) references billing.approval_actions(key, moves_money),
    check ((amount_cents is not null) = moves_money),
    check ((state = 'stale') = (stale_reason is not null)),
    check ((state = 'pending') = (decided_at is null)),
    check (state <> 'pending' or needed >= 1),
    check (decided_at is null or decided_at >= requested_at)
);
create unique index approvals_one_pending on billing.approvals(subject) where state = 'pending';
create index approvals_ended on billing.approvals(subject, decided_at) where state <> 'pending';
create index approvals_by_state on billing.approvals(state, requested_at, id);
create index approvals_day_sum on billing.approvals(requested_by, action, requested_at)
    where state in ('pending', 'applied');
create index approvals_solo on billing.approvals(requested_at) where needed = 0 and state = 'applied';
alter table billing.approvals enable row level security;
alter table billing.approvals force row level security;

create function billing.approval_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'a request is never deleted' using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if tg_op = 'INSERT' then
        if not (new.state = 'pending' or (new.state = 'applied' and new.needed = 0))
           or new.requested_by = identity.bootstrap_actor() then
            raise exception 'a person''s request is written waiting, or applied when it needs nobody'
                using errcode = 'RD403', hint = 'billing_immutable';
        end if;
        new.requested_at := now();
        new.decided_at := case when new.state = 'pending' then null else clock_timestamp() end;
        return new;
    end if;
    if (new.id, new.action, new.moves_money, new.tenant_id, new.amount_cents, new.subject, new.ref_id, new.payload,
        new.requested_by, new.requested_at, new.needed)
       is distinct from (old.id, old.action, old.moves_money, old.tenant_id, old.amount_cents, old.subject, old.ref_id,
                         old.payload, old.requested_by, old.requested_at, old.needed)
       or (new.state <> old.state and old.state <> 'pending')
       or (new.state = old.state and (new.decided_at, new.stale_reason)
                                     is distinct from (old.decided_at, old.stale_reason)) then
        raise exception 'a request keeps what was asked, and ends once'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if (new.state = 'applied'
        and ((select count(*) from billing.approval_votes v where v.approval_id = new.id and v.approve) < new.needed
             or exists (select 1 from billing.approval_votes v where v.approval_id = new.id and not v.approve)))
       or (new.state = 'rejected'
           and not exists (select 1 from billing.approval_votes v where v.approval_id = new.id and not v.approve)) then
        raise exception 'a request applies only with its approvals, and is rejected only by a vote'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.state <> old.state then
        new.decided_at := clock_timestamp();
    end if;
    return new;
end $$;
create trigger approvals_guard before insert or update or delete on billing.approvals
    for each row execute function billing.approval_guard();
create trigger approvals_no_truncate before truncate on billing.approvals
    for each statement execute function billing.append_only();

-- Each decision on a request. One vote per staff member per request, cast while it waits, never by its requester;
-- votes never change.
create table billing.approval_votes(
    approval_id uuid not null references billing.approvals(id),
    staff_id uuid not null references identity.users(id),
    approve boolean not null,
    reason text check (billing.text_ok(reason, 200)),
    at timestamptz not null default now(),
    primary key (approval_id, staff_id)
);

create function billing.approval_vote_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if not exists (select 1 from billing.approvals a
                   where a.id = new.approval_id and a.state = 'pending' and a.requested_by <> new.staff_id)
       or new.staff_id = identity.bootstrap_actor() then
        raise exception 'a vote is cast on a waiting request, by a person other than its requester'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    new.at := now();
    return new;
end $$;
create trigger approval_votes_guard before insert on billing.approval_votes
    for each row execute function billing.approval_vote_guard();
create trigger approval_votes_append_only before update or delete on billing.approval_votes
    for each row execute function billing.append_only();
create trigger approval_votes_no_truncate before truncate on billing.approval_votes
    for each statement execute function billing.append_only();

-- Lines and the account opening read a tenant's device links, past ones included.
create index vehicle_devices_by_tenant on fleet.vehicle_devices(tenant_id, effective_from);
create index audit_log_advertised on audit.log(at) where what = 'core.collection_shortcode_advertised';
create index audit_log_feature_added on audit.log(at) where what = 'billing.package_feature_set';

-- Starting data. Staff change all of it in the panel. The seed rows carry no author and start at the origin, before
-- billing can start.
insert into billing.features(key, description) values
    ('payments', 'M-Pesa fares matched to vehicles and trips'),
    ('alerts', 'SMS alerts to owners'),
    ('reports', 'Reports in the app'),
    ('learned_places', 'Stages learned from where vehicles stop'),
    ('remote_commands', 'Commands sent to trackers from the app'),
    ('reports_csv', 'Reports as CSV files');

insert into billing.packages(code, name, rank, sort_order) values
    ('basic', 'Basic', 10, 10), ('standard', 'Standard', 20, 20), ('premium', 'Premium', 30, 30);

insert into billing.package_terms(package_code, from_at, price_cents, period_days, due_days)
select code, billing.origin(), price, 30, 7
from (values ('basic', 100000), ('standard', 180000), ('premium', 250000)) t(code, price);

insert into billing.package_features(package_code, feature)
select 'standard', f from unnest(array['payments', 'alerts', 'reports']) f
union all
select 'premium', f from unnest(array['payments', 'alerts', 'reports', 'learned_places', 'remote_commands',
                                      'reports_csv']) f;

insert into billing.settings default values;

insert into billing.approval_actions(key, label, moves_money, permission, ends_run) values
    ('credit_note', 'Credit note', true, 'customer_billing_edit', true),
    ('receipt_record', 'Cash or bank receipt', true, 'customer_billing_edit', true),
    ('collection_record', 'M-Pesa payment entered by staff', true, 'customer_billing_edit', true),
    ('receipt_assign', 'Assign a held receipt', true, 'customer_billing_edit', true),
    ('receipt_reassign', 'Move a receipt to another tenant', true, 'customer_billing_edit', true),
    ('refund', 'Refund to the payer', true, 'customer_billing_edit', false),
    ('approval_rule', 'Change an approval rule', false, 'platform_settings', true);

insert into billing.approval_rules(action, moves_money, from_at, approvals_needed, above_cents, delay)
select k.key, k.moves_money, billing.origin(), case when k.key = 'credit_note' then 0 else 1 end,
       case when k.moves_money then 250000 else 0 end, interval '1 day'
from billing.approval_actions k;

-- Money in: Rada's own shortcodes, what money paid to them becomes, how it is applied and returned, and the daily
-- check against the paybill statement. Paste after billing.invoices, which billing.allocations references.
-- Three rules shape these tables.
-- One, a shortcode is Rada's or a tenant's, never both. The list lives in core because payments and fleet consult
-- it and must not depend on billing; the procedures on both sides refuse an overlap.
-- Two, money is believed in steps. An M-Pesa receipt is unverified until Rada's own call to Safaricom shows the
-- same transaction, and the database refuses a usable M-Pesa receipt that carries no verification.
-- Three, the ledger is append-only. Allocations, refunds and reconciliations are never rewritten, and a receipt keeps
-- its amount, reference and times for life. A correction is a new row.

-- Rada's own paybills and tills. A row is never deleted: payments are routed by the row in force at their own
-- trans_time, so a retired shortcode still routes what was paid to it before. Retiring takes two staff members, one
-- to ask and another to approve, because a wrong retirement sends Rada's money down the fare path. Only a paybill may
-- be advertised in an SMS (a till payment carries no account number), and only one at a time. Advertising takes two
-- staff members as well, because every billing SMS names the advertised number: an advertised row always records
-- who asked and a different person who approved.
create table core.collection_shortcodes(
    shortcode text primary key check (shortcode ~ '^[0-9]{5,7}$'),
    kind text not null check (kind in ('paybill', 'till')),
    label text not null check (billing.text_ok(label, 80)),
    advertised boolean not null default false,
    added_by uuid not null references identity.users(id),
    added_at timestamptz not null default now(),
    retire_asked_by uuid references identity.users(id),
    retire_asked_at timestamptz,
    retire_approved_by uuid references identity.users(id),
    retired_at timestamptz,
    advertise_asked_by uuid references identity.users(id),
    advertise_asked_at timestamptz,
    advertise_approved_by uuid references identity.users(id),
    advertised_at timestamptz,
    version integer not null default 1 check (version >= 1),
    check (not advertised or (kind = 'paybill' and retired_at is null)),
    check ((advertise_asked_by is null) = (advertise_asked_at is null)),
    check (advertise_asked_at is null or (kind = 'paybill' and retired_at is null)),
    check (advertised = (advertise_approved_by is not null)),
    check ((advertise_approved_by is null) = (advertised_at is null)),
    check (not advertised
           or (advertise_asked_by is not null and advertise_approved_by <> advertise_asked_by
               and advertised_at >= advertise_asked_at)),
    check ((retire_asked_by is null) = (retire_asked_at is null)),
    check ((retire_approved_by is null) = (retired_at is null)),
    check (retired_at is null
           or (retire_asked_by is not null and retire_approved_by <> retire_asked_by and retired_at >= retire_asked_at))
);
create unique index collection_shortcodes_one_advertised on core.collection_shortcodes((true)) where advertised;

-- The number, its kind, its label and who added it are fixed; a retired row is fixed whole. A retirement request may
-- be withdrawn or refused, which clears it, until it is approved.
create function core.collection_shortcode_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' then
        raise exception 'a collection shortcode is never deleted' using errcode = 'RD403', hint = 'shortcode_immutable';
    end if;
    if new.shortcode <> old.shortcode or new.kind <> old.kind or new.label <> old.label
       or new.added_by <> old.added_by or new.added_at <> old.added_at or old.retired_at is not null then
        raise exception 'a collection shortcode keeps its number, kind, label and history'
            using errcode = 'RD403', hint = 'shortcode_immutable';
    end if;
    return new;
end $$;
create trigger collection_shortcodes_guard before update or delete on core.collection_shortcodes
    for each row execute function core.collection_shortcode_guard();
create trigger collection_shortcodes_no_truncate before truncate on core.collection_shortcodes
    for each statement execute function core.collection_shortcode_guard();

-- Money paid to one of Rada's shortcodes is a collection payment. It has no tenant, vehicle or trip, and every fare
-- read names its states, so it never reaches a hesabu or a match. trans_id stays unique across fares and collections,
-- so one M-Pesa transaction is never both. A collection may be larger than a fare, because one payment can settle a
-- fleet's invoice, and only the column bounds it: the paybill statement is its evidence. The adapter's ceiling bounds
-- what a confirmation may claim; staff record a larger statement line through billing.collection_record, with a second
-- person above the day bound, and Pull compares the amount exactly. A reversed row may carry either size, because a
-- fare and a collection are both reversed in place.
-- daraja_billing is the billing confirmation URL, with its own path secret.
-- receipted_at marks a collection the receipt job has turned into a receipt, and unwound_at a reversed one whose
-- receipt it has unwound, each set once in the same transaction as the receipt change. So the job and the drain test
-- read only the payments still in flight, never the whole history.
alter table payments.inbox drop constraint inbox_source_check,
    add constraint inbox_source_check
        check (source in ('daraja_c2b', 'daraja_billing', 'daraja_status', 'sms', 'manual'));
alter table payments.payments drop constraint payments_source_check,
    add constraint payments_source_check check (source in ('daraja_c2b', 'daraja_billing', 'sms', 'manual'));
alter table payments.payments drop constraint payments_state_check,
    add constraint payments_state_check
        check (state in ('pending', 'matched', 'unmatched', 'assigned', 'rejected', 'reversed', 'collection')),
    add constraint payments_collection_has_no_owner
        check (state <> 'collection' or (tenant_id is null and vehicle_id is null and trip_id is null));
alter table payments.payments drop constraint payments_amount_cents_check,
    add constraint payments_amount_cents_check check (amount_cents >= 1),
    add constraint payments_fare_amount check (amount_cents <= 10000000 or state in ('collection', 'reversed'));
alter table payments.payments add column receipted_at timestamptz, add column unwound_at timestamptz,
    add constraint payments_receipted_collection check (receipted_at is null or state in ('collection', 'reversed')),
    add constraint payments_unwound_receipted
        check (unwound_at is null or (state = 'reversed' and receipted_at is not null));
create index payments_to_receipt on payments.payments(trans_time) where state = 'collection' and receipted_at is null;
create index payments_to_unwind on payments.payments(created_at)
    where state = 'reversed' and receipted_at is not null and unwound_at is null;
create index payments_collection_proof on payments.payments(shortcode)
    where state = 'collection' and source = 'daraja_billing';
create index inbox_billing_mismatch on payments.inbox((parsed ->> 'shortcode'), received_at)
    where source = 'daraja_billing' and status = 'mismatch';

-- Money in, whatever the door: an M-Pesa payment to a Rada shortcode, or cash or a bank transfer recorded by finance.
-- tenant_id is null only for money held for staff, reversed while held, or recorded by staff for an account number
-- that names nobody and waiting for a second staff member: an account number that fails its check digit names nobody.
-- An M-Pesa receipt becomes usable only once verified, by Pull Transactions, by Transaction Status, or with
-- verification off ('off'), and a check refuses any other way in. allocated_cents and refunded_cents move in the same
-- transaction as each allocation and each refund, so the database itself refuses money applied or returned twice, and
-- only an active receipt holds money on invoices. refunded_cents counts a refund from the moment it is recorded, so
-- money a second staff member is still deciding on is never applied meanwhile; a rejected refund gives it back.
create table billing.receipts(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid references tenancy.tenants(id),
    method text not null check (method in ('mpesa', 'cash', 'bank')),
    payment_id uuid unique references payments.payments(id),
    reference text not null check (billing.text_ok(reference, 60)),
    account_ref text check (char_length(account_ref) <= 40),
    amount_cents bigint not null check (amount_cents between 1 and 10000000000),
    allocated_cents bigint not null default 0,
    refunded_cents bigint not null default 0,
    paid_at timestamptz not null,
    received_at timestamptz not null default now(),
    state text not null check (state in ('unverified', 'pending', 'held', 'active', 'reversed')),
    hold_reason text check (hold_reason in ('reference_invalid', 'wrong_door', 'time_out_of_bound',
                                            'unverified_failed', 'approval_rejected', 'staff_hold')),
    verified_by text check (verified_by in ('pull', 'status', 'off')),
    verified_at timestamptz,
    recorded_by uuid references identity.users(id),
    note text check (billing.text_ok(note, 200)),
    version integer not null default 1 check (version >= 1),
    unique (method, reference),
    check ((method = 'mpesa') = (payment_id is not null)),
    check (method <> 'mpesa' or reference ~ '^[A-Za-z0-9]{1,40}$'),
    check (method = 'mpesa' or recorded_by is not null),
    check ((state = 'held') = (hold_reason is not null)),
    check (tenant_id is not null or state in ('pending', 'held', 'reversed')),
    check (state <> 'unverified' or method = 'mpesa'),
    check ((verified_by is null) = (verified_at is null)),
    check (state <> 'active' or method <> 'mpesa' or verified_by is not null),
    check (allocated_cents >= 0 and refunded_cents >= 0 and allocated_cents + refunded_cents <= amount_cents),
    check (state = 'active' or allocated_cents = 0)
);
create index receipts_by_tenant on billing.receipts(tenant_id, paid_at desc) where tenant_id is not null;
create index receipts_open on billing.receipts(tenant_id, paid_at, id)
    where state = 'active' and allocated_cents + refunded_cents < amount_cents;
create index receipts_in_flight on billing.receipts(tenant_id, paid_at) where state in ('unverified', 'pending');
create index receipts_held on billing.receipts(received_at, id) where state = 'held';
create index receipts_mpesa_paid on billing.receipts(paid_at, reference) where method = 'mpesa';
alter table billing.receipts enable row level security;
alter table billing.receipts force row level security;

-- What a receipt is never allowed to lose: its door, reference, amount and times, and a verification once given.
-- States move only forward: unverified to active, held or reversed; pending (a staff entry waiting for a second
-- person) to active, held, unverified or reversed; held to active or unverified (assigned) or reversed; active to
-- reversed.
-- A tenant is set on assignment, and changed only by reassigning an active receipt; it is never cleared. A tenant
-- changes only while nothing is allocated, so money on one tenant's invoices never moves with the receipt to another.
create function billing.receipt_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' then
        raise exception 'a receipt is never deleted' using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.id <> old.id or new.method <> old.method or new.payment_id is distinct from old.payment_id
       or new.reference <> old.reference or new.account_ref is distinct from old.account_ref
       or new.amount_cents <> old.amount_cents or new.paid_at <> old.paid_at or new.received_at <> old.received_at
       or new.recorded_by is distinct from old.recorded_by
       or (old.verified_by is not null and (new.verified_by is distinct from old.verified_by
                                            or new.verified_at is distinct from old.verified_at)) then
        raise exception 'a receipt keeps its door, reference, amount, times and verification'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.state <> old.state and not (
           (old.state = 'unverified' and new.state in ('active', 'held', 'reversed'))
        or (old.state = 'pending' and new.state in ('active', 'held', 'unverified', 'reversed'))
        or (old.state = 'held' and new.state in ('active', 'unverified', 'reversed'))
        or (old.state = 'active' and new.state = 'reversed')) then
        raise exception 'a receipt cannot go from % to %', old.state, new.state
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.tenant_id is distinct from old.tenant_id
       and (new.tenant_id is null or old.state not in ('held', 'active')
            or (old.state = 'active' and new.state <> 'active')) then
        raise exception 'a receipt changes tenant only by assignment or reassignment'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    if new.tenant_id is distinct from old.tenant_id and (old.allocated_cents <> 0 or new.allocated_cents <> 0) then
        raise exception 'release a receipt''s allocations before it changes tenant'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger receipts_guard before update or delete on billing.receipts
    for each row execute function billing.receipt_guard();
create trigger receipts_no_truncate before truncate on billing.receipts
    for each statement execute function billing.receipt_guard();

-- Which receipt paid which invoice. A negative row releases an earlier one, after a reversal, a reassignment, or a
-- credit that left the invoice overpaid, so each invoice's and receipt's history can be replayed. The row's tenant is
-- the invoice's, which the composite key enforces; billing.invoices needs unique (id, tenant_id) for it.
create table billing.allocations(
    id bigint generated always as identity primary key,
    receipt_id uuid not null references billing.receipts(id),
    invoice_id uuid not null,
    tenant_id uuid not null references tenancy.tenants(id),
    amount_cents bigint not null check (amount_cents <> 0 and amount_cents between -10000000000 and 10000000000),
    reason text not null check (reason in ('settle', 'credit_release', 'reversal', 'reassign')),
    created_at timestamptz not null default now(),
    foreign key (invoice_id, tenant_id) references billing.invoices(id, tenant_id)
);
create index allocations_by_invoice on billing.allocations(invoice_id, id);
create index allocations_by_receipt on billing.allocations(receipt_id, id);
alter table billing.allocations enable row level security;
alter table billing.allocations force row level security;
create trigger allocations_append_only before update or delete on billing.allocations
    for each row execute function billing.append_only();
create trigger allocations_no_truncate before truncate on billing.allocations
    for each statement execute function billing.append_only();

-- Money is applied only from an active receipt of the invoice's tenant. billing.allocation_add checks it as it
-- writes; this checks it at commit, against the receipt as the transaction leaves it, so a path that went round
-- allocation_add is still refused. It reads under the caller's RLS context, so without bypass it refuses, never
-- passes.
create function billing.allocation_check() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if new.amount_cents > 0 and not exists (
           select 1 from billing.receipts r
           where r.id = new.receipt_id and r.state = 'active' and r.tenant_id = new.tenant_id) then
        raise exception 'an allocation comes from an active receipt of the invoice''s tenant'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return null;
end $$;
create constraint trigger allocations_receipt_tenant after insert on billing.allocations
    deferrable initially deferred for each row execute function billing.allocation_check();

-- Collection payments the receipt job could not take. Each is set aside with its error and retried after a growing
-- wait, so it never fails the rest of its page or takes a page slot on every pass; the row goes once the payment is
-- taken. Only the code and the hint are kept, because a message can quote the data. The job trims the hint.
create table billing.intake_errors(
    payment_id uuid primary key references payments.payments(id),
    sqlstate text not null check (sqlstate ~ '^[0-9A-Z]{5}$'),
    hint text check (char_length(hint) <= 200),
    attempts integer not null default 1 check (attempts between 1 and 1000000),
    first_at timestamptz not null default now(),
    last_at timestamptz not null default now(),
    retry_at timestamptz not null,
    check (last_at >= first_at and retry_at >= last_at)
);
create index intake_errors_due on billing.intake_errors(retry_at);

-- Money returned to a payer through the M-Pesa portal, recorded afterwards with the portal's reference. A refund
-- never changes its receipt's state: a recorded one adds to the receipt's refunded_cents, so the receipt can pay less,
-- and a rejected one takes it off again.
-- Above the approval bound it waits as pending for a second staff member. Only its decision may change, once.
create table billing.refunds(
    id uuid primary key default gen_random_uuid(),
    receipt_id uuid not null references billing.receipts(id),
    amount_cents bigint not null check (amount_cents between 1 and 10000000000),
    mpesa_reference text not null unique check (mpesa_reference ~ '^[A-Z0-9]{1,40}$'),
    state text not null check (state in ('pending', 'applied', 'rejected')),
    recorded_by uuid not null references identity.users(id),
    recorded_at timestamptz not null default now(),
    decided_at timestamptz,
    check ((state = 'pending') = (decided_at is null)),
    check (decided_at is null or decided_at >= recorded_at)
);
create index refunds_by_receipt on billing.refunds(receipt_id);

create function billing.refund_guard() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    if tg_op <> 'UPDATE' or old.state <> 'pending'
       or (new.id, new.receipt_id, new.amount_cents, new.mpesa_reference, new.recorded_by, new.recorded_at)
          is distinct from (old.id, old.receipt_id, old.amount_cents, old.mpesa_reference, old.recorded_by,
                            old.recorded_at) then
        raise exception 'a refund is append-only; only a pending one may be decided, once'
            using errcode = 'RD403', hint = 'billing_immutable';
    end if;
    return new;
end $$;
create trigger refunds_guard before update or delete on billing.refunds
    for each row execute function billing.refund_guard();
create trigger refunds_no_truncate before truncate on billing.refunds
    for each statement execute function billing.refund_guard();

-- Finance's daily check of the M-Pesa receipts against the paybill statement, by Nairobi calendar day, because the
-- statement cuts at midnight. Rada's side is computed by the procedure, never typed. A day may be recorded again for
-- a corrected statement: every record is kept, and the newest stands.
create table billing.reconciliations(
    id bigint generated always as identity primary key,
    day date not null,
    receipts integer not null check (receipts >= 0),
    amount_cents bigint not null check (amount_cents >= 0),
    statement_receipts integer not null check (statement_receipts >= 0),
    statement_amount_cents bigint not null check (statement_amount_cents >= 0),
    by_user uuid not null references identity.users(id),
    at timestamptz not null default now(),
    note text check (billing.text_ok(note, 500))
);
create index reconciliations_by_day on billing.reconciliations(day, at desc);
create trigger reconciliations_append_only before update or delete on billing.reconciliations
    for each row execute function billing.append_only();
create trigger reconciliations_no_truncate before truncate on billing.reconciliations
    for each statement execute function billing.append_only();
