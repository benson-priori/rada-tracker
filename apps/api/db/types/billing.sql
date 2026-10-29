-- billing composite types. Append-only: attributes may be added at the end, never renamed or retyped.
-- Every amount is integer cents. receipt_t and mpesa_day_t are the adapters', in this file beside these.
do $$ begin
    create type billing.package_t as (
        code text,
        name text,
        rank integer,
        sort_order integer,
        active boolean,
        price_cents integer,
        period_days integer,
        due_days integer,
        terms_from timestamptz,
        next_price_cents integer,
        next_period_days integer,
        next_due_days integer,
        next_from timestamptz,
        features text[],
        version integer
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.account_t as (
        tenant_id uuid,
        account_no text,
        trial_ends_on date,
        period_id uuid,
        period_kind text,
        period_starts_on date,
        period_ends_on date,
        next_mark_on date,
        next_starts_on date,
        package_now text,
        package_next text,
        applies_on date,
        price_cents integer,
        next_price_cents integer,
        credit_cents bigint,
        restricted_since timestamptz,
        restricted_for uuid,
        version integer
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.invoice_t as (
        id uuid,
        tenant_id uuid,
        period_id uuid,
        boundary_on date,
        number text,
        status text,
        issued_at timestamptz,
        due_on date,
        clock_on date,
        total_cents bigint,
        credited_cents bigint,
        paid_cents bigint,
        reminded_step integer,
        version integer,
        last_extended_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.invoice_line_t as (
        invoice_id uuid,
        vehicle_id uuid,
        plate text,
        period_id uuid,
        kind text,
        package_code text,
        from_on date,
        to_on date,
        amount_cents bigint
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.allocation_t as (
        id bigint,
        receipt_id uuid,
        invoice_id uuid,
        amount_cents bigint,
        reason text,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.credit_note_t as (
        id uuid,
        invoice_id uuid,
        amount_cents bigint,
        reason text,
        created_by uuid,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.approval_t as (
        id uuid,
        action text,
        tenant_id uuid,
        amount_cents bigint,
        subject text,
        ref_id uuid,
        payload jsonb,
        requested_by uuid,
        requested_at timestamptz,
        needed integer,
        approvals integer,
        state text,
        stale_reason text,
        decided_at timestamptz,
        version integer
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.approval_rule_t as (
        action text,
        label text,
        moves_money boolean,
        permission text,
        approvals_needed integer,
        above_cents bigint,
        delay interval,
        from_at timestamptz,
        set_by uuid,
        next_approvals_needed integer,
        next_above_cents bigint,
        next_delay interval,
        next_from_at timestamptz,
        version integer
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.settings_t as (
        trial_days integer,
        reminder_days integer[],
        pause_after_days integer,
        reminder_at time,
        mark_days integer,
        flag_bound_cents bigint,
        new_lookback_days integer,
        issue_settle interval,
        verify_mpesa boolean,
        billing_from timestamptz,
        version integer
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.tenant_price_t as (
        package_code text,
        price_cents integer,
        reason text,
        from_at timestamptz,
        set_by uuid,
        set_at timestamptz,
        in_force boolean
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.set_aside_t as (
        kind text,
        ref text,
        sqlstate text,
        hint text,
        attempts integer,
        first_at timestamptz,
        retry_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.preview_line_t as (
        tenant_id uuid,
        boundary_on date,
        vehicle_id uuid,
        plate text,
        kind text,
        package_code text,
        from_on date,
        to_on date,
        amount_cents bigint
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.reconciliation_t as (
        day date,
        receipts integer,
        amount_cents bigint,
        statement_receipts integer,
        statement_amount_cents bigint,
        diff_receipts integer,
        diff_cents bigint
    );
exception when duplicate_object then null; end $$;

-- For db/types/billing.sql, beside db's billing types. Append-only: attributes may be added at the end, never renamed
-- or retyped.
do $$ begin
    create type billing.receipt_t as (
        id uuid,
        tenant_id uuid,
        method text,
        payment_id uuid,
        reference text,
        account_ref text,
        amount_cents bigint,
        allocated_cents bigint,
        refunded_cents bigint,
        paid_at timestamptz,
        received_at timestamptz,
        state text,
        hold_reason text,
        verified_by text,
        verified_at timestamptz,
        recorded_by uuid,
        note text,
        shortcode text,
        payer_masked text,
        version integer
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type billing.mpesa_day_t as (
        trans_id text,
        amount_cents bigint,
        trans_time timestamptz,
        shortcode text,
        receipt_id uuid,
        state text,
        hold_reason text,
        tenant_id uuid,
        account_ref text,
        payer_masked text
    );
exception when duplicate_object then null; end $$;
