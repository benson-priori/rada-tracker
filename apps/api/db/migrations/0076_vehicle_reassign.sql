-- A vehicle enrolled under the wrong fleet is moved, not deleted and built again: fleet.vehicle_reassign carries its
-- current state (the vehicle, the open tracker link, the tracker itself, its latest position and the trip engine's
-- state) to the destination fleet and leaves every historical row - trips, vehicle and odometer days, excursions,
-- payments, invoice lines, alerts, learned visits and install jobs - with the fleet that earned it. The money side
-- does not travel: the open payment target is closed, because the price and the package belong to the fleet.
-- Only a staff super holds vehicle_reassign, and the route asks for a step-up, because the move crosses a tenant
-- boundary and no owner may ever ask for it.
insert into identity.permission_matrix(kind, role, perm) values ('staff', 'super', 'vehicle_reassign');
