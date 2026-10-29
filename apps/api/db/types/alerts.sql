-- alerts composite types. Append-only: attributes may be added at the end, never renamed or retyped.
-- alert_t carries the plate because every screen that lists an alert shows it next to a plate. notification_t
-- never carries the params or the destination: the list exists to say what happened, not to repeat the message.
do $$ begin
    create type alerts.alert_t as (
        id uuid,
        tenant_id uuid,
        vehicle_id uuid,
        plate text,
        trip_id uuid,
        kind text,
        severity text,
        title text,
        body text,
        payload jsonb,
        status text,
        occurrences integer,
        raised_at timestamptz,
        last_seen_at timestamptz,
        acknowledged_at timestamptz,
        acknowledged_by uuid,
        resolved_at timestamptz,
        resolved_by uuid,
        resolution_note text
    );
exception when duplicate_object then null;
end $$;

do $$ begin
    create type alerts.notification_t as (
        id bigint,
        tenant_id uuid,
        alert_id uuid,
        user_id uuid,
        channel text,
        template text,
        severity text,
        status text,
        attempts integer,
        last_error text,
        created_at timestamptz,
        not_before timestamptz,
        expires_at timestamptz,
        sent_at timestamptz
    );
exception when duplicate_object then null;
end $$;

-- What the provider last reported for a sent notification, from alerts.delivery_reports.
do $$ begin
    alter type alerts.notification_t add attribute delivery text;
    alter type alerts.notification_t add attribute delivery_reason text;
    alter type alerts.notification_t add attribute delivery_at timestamptz;
exception when duplicate_column then null;
end $$;
