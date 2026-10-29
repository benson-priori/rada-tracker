-- payments composite types. Append-only: attributes may be added at the end, never renamed or retyped.
-- Every amount is integer cents. payment_t carries the plate because every screen that shows money shows it
-- next to a plate, and state is the word a report must be able to separate on: matched is measured money,
-- assigned is stated money.
do $$ begin
    create type payments.payment_t as (
        id uuid,
        tenant_id uuid,
        trans_id text,
        source text,
        amount_cents integer,
        trans_time timestamptz,
        operating_day date,
        shortcode text,
        account_ref text,
        payer_masked text,
        vehicle_id uuid,
        plate text,
        trip_id uuid,
        state text,
        reason text,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type payments.cash_handin_t as (
        id uuid,
        tenant_id uuid,
        vehicle_id uuid,
        plate text,
        operating_day date,
        amount_cents integer,
        note text,
        by_user uuid,
        updated_at timestamptz
    );
exception when duplicate_object then null; end $$;
do $$ begin
    alter type payments.cash_handin_t add attribute version integer;
exception when duplicate_column then null; end $$;
