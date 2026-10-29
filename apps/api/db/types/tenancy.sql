-- tenancy.membership_t: what tenancy.assert_member returns. vehicle_scope null means every vehicle; role
-- support_grant marks a staff actor reading under an active support grant. Append-only.
do $$ begin
    create type tenancy.membership_t as (
        tenant_id uuid,
        role text,
        vehicle_scope text[]
    );
exception when duplicate_object then null; end $$;

-- tenancy.tenant_t: a tenant with its current owner.
do $$ begin
    create type tenancy.tenant_t as (
        id uuid,
        kind text,
        name text,
        status text,
        owner_user_id uuid,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

-- tenancy.member_t: an active member as listed to the team.
do $$ begin
    create type tenancy.member_t as (
        tenant_id uuid,
        user_id uuid,
        role text,
        vehicle_scope text[],
        name text,
        phone text,
        since timestamptz
    );
exception when duplicate_object then null; end $$;

-- tenancy.invite_t: an open invite (never the token hash).
do $$ begin
    create type tenancy.invite_t as (
        id uuid,
        tenant_id uuid,
        phone text,
        role text,
        vehicle_scope text[],
        invited_by uuid,
        expires_at timestamptz,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

-- tenancy.transfer_t: an ownership transfer and its progress.
do $$ begin
    create type tenancy.transfer_t as (
        id uuid,
        tenant_id uuid,
        from_user uuid,
        to_user uuid,
        status text,
        started_at timestamptz,
        accepted_at timestamptz,
        confirmed_by uuid,
        confirmed_at timestamptz,
        completed_at timestamptz,
        expires_at timestamptz
    );
exception when duplicate_object then null; end $$;
