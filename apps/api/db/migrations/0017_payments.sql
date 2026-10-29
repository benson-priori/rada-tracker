-- payments: the money. Three rules shape these tables.
-- One, nothing is judged at the door: payments.inbox holds the raw request body as bytes, append-only, before
-- any parsing, so a body we cannot read today is still there tomorrow.
-- Two, deduplication is on payments.trans_id, not on the inbox: Safaricom retries confirmations, so two inbox
-- rows with one TransID are both evidence and exactly one of them becomes a payment.
-- Three, money is integer cents, never floating point, and every amount has a ceiling, because an unbounded
-- amount is a bug waiting to be a loss.
create table payments.inbox(
    id bigint generated always as identity primary key,
    source text not null check (source in ('daraja_c2b', 'daraja_status', 'sms', 'manual')),
    raw bytea not null check (length(raw) between 1 and 65536),
    headers jsonb not null default '{}'::jsonb check (jsonb_typeof(headers) = 'object'),
    peer text check (length(peer) <= 64),
    received_at timestamptz not null default now(),
    status text not null default 'new'
        check (status in ('new', 'parsed', 'accepted', 'unparseable', 'mismatch', 'rejected')),
    trans_id text check (trans_id ~ '^[A-Za-z0-9]{1,40}$'),
    parsed jsonb check (parsed is null or jsonb_typeof(parsed) = 'object'),
    error text check (length(error) <= 200),
    payment_id uuid,
    processed_at timestamptz
);
create index inbox_by_status on payments.inbox(status, received_at) where status in ('new', 'parsed');
create index inbox_by_received on payments.inbox(received_at);
create index inbox_by_trans on payments.inbox(trans_id) where trans_id is not null;

-- The raw body, its source and when it arrived are evidence: they may be read and annotated, never rewritten.
create function payments.block_inbox_rewrite() returns trigger language plpgsql as $$
begin
    if new.raw <> old.raw or new.source <> old.source or new.received_at <> old.received_at then
        raise exception 'the inbox row is evidence' using errcode = 'RD403', hint = 'inbox_immutable';
    end if;
    return new;
end $$;
create trigger inbox_append_only before update on payments.inbox
    for each row execute function payments.block_inbox_rewrite();
create trigger inbox_no_delete before delete or truncate on payments.inbox
    for each statement execute function audit.block_change();

create table payments.payments(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid references tenancy.tenants(id),
    trans_id text not null unique check (trans_id ~ '^[A-Za-z0-9]{1,40}$'),
    source text not null check (source in ('daraja_c2b', 'sms', 'manual')),
    amount_cents integer not null check (amount_cents between 1 and 10000000),
    trans_time timestamptz not null,
    operating_day date not null,
    shortcode text check (shortcode ~ '^[0-9]{5,9}$'),
    account_ref text check (length(account_ref) <= 40),
    payer_masked text check (length(payer_masked) <= 20),
    vehicle_id uuid references fleet.vehicles(id),
    trip_id uuid references trips.trips(id),
    state text not null check (state in ('matched', 'unmatched', 'assigned', 'rejected', 'reversed')),
    reason text check (length(reason) <= 200),
    inbox_id bigint references payments.inbox(id),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (state not in ('matched', 'assigned') or (vehicle_id is not null and trip_id is not null)),
    check (state <> 'matched' or tenant_id is not null)
);
create index payments_by_day on payments.payments(tenant_id, operating_day, trans_time desc);
create index payments_by_trip on payments.payments(trip_id) where trip_id is not null;
create index payments_unmatched on payments.payments(state, trans_time desc) where state = 'unmatched';
create index payments_by_vehicle_day on payments.payments(vehicle_id, operating_day) where vehicle_id is not null;
alter table payments.payments enable row level security;
alter table payments.payments force row level security;

-- Who attached a payment to a trip by hand, and why. Kept separately from the payment so the trail survives a
-- later reversal of the same payment.
create table payments.assignments(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    payment_id uuid not null references payments.payments(id),
    trip_id uuid not null references trips.trips(id),
    vehicle_id uuid not null references fleet.vehicles(id),
    reason text not null check (length(reason) between 1 and 200),
    by_user uuid not null references identity.users(id),
    at timestamptz not null default now()
);
create index assignments_by_payment on payments.assignments(payment_id, at desc);
alter table payments.assignments enable row level security;
alter table payments.assignments force row level security;

create table payments.cash_handins(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    vehicle_id uuid not null references fleet.vehicles(id),
    operating_day date not null,
    amount_cents integer not null check (amount_cents between 0 and 10000000),
    note text check (length(note) <= 200),
    by_user uuid not null references identity.users(id),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create unique index cash_handins_one_per_day on payments.cash_handins(vehicle_id, operating_day);
alter table payments.cash_handins enable row level security;
alter table payments.cash_handins force row level security;

-- The answer to "what does Safaricom say about this transaction", kept next to the inbox because it answers a
-- question rather than reporting a payment.
create table payments.status_results(
    id bigint generated always as identity primary key,
    trans_id text check (trans_id ~ '^[A-Za-z0-9]{1,40}$'),
    conversation_id text check (length(conversation_id) <= 80),
    raw jsonb not null check (jsonb_typeof(raw) = 'object'),
    received_at timestamptz not null default now()
);
create unique index status_results_one_per_question on payments.status_results(trans_id, conversation_id);
