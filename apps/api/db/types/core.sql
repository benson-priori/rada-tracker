-- core composite types. Append-only: attributes may be added at the end, never renamed or retyped.
do $$ begin
    create type core.collection_shortcode_t as (
        shortcode text,
        kind text,
        label text,
        advertised boolean,
        added_by uuid,
        added_at timestamptz,
        retire_asked_by uuid,
        retire_asked_at timestamptz,
        retire_approved_by uuid,
        retired_at timestamptz,
        version integer,
        advertise_asked_by uuid,
        advertise_asked_at timestamptz,
        advertise_approved_by uuid,
        advertised_at timestamptz
    );
exception when duplicate_object then null; end $$;
do $$ begin
    create type core.sms_wording_t as (
        key text,
        text text,
        version integer,
        guarded boolean,
        updated_at timestamptz,
        updated_by uuid
    );
exception when duplicate_object then null; end $$;
