-- alerts.notifications remembers who a notice was meant for and which claim holds it.
-- permission and vehicle_id are what alerts.notify_members chose the recipient by, so the claim can apply the same
-- rule again at send time: a member who lost the plate or the permission while the row waited is not sent it. A
-- notification queued for one named member (alerts.notification_enqueue) has neither.
-- claim_seq is a token issued afresh by every claim. begin_send and mark require it, so a worker that lost its
-- claim to the sweep and a later claim cannot both pass the send fence, whatever the worker names are.
alter table alerts.notifications
    add column permission text,
    add column vehicle_id uuid references fleet.vehicles(id),
    add column claim_seq bigint;
alter table alerts.notifications add constraint notifications_claimed_has_token
    check (status <> 'claimed' or claim_seq is not null);
create sequence alerts.notification_claims;
