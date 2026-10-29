# API integration

The reviewed API's checked-in OpenAPI contains 62 schemas and 52 HTTP operations. It is the source for served contracts. The old archive snapshot and dataclass schemas describe additional proposed workflows; they do not establish endpoints.

## Connected reads

| Feature                     | Served paths                                                                  | Frontend contract and behavior                                                                                                      |
| --------------------------- | ----------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Fleet                       | `/fleet/vehicles`                                                             | `VehiclesOut` / `VehicleOut`; no `tenant_id` or generic cursor; plate prefix, status and limit only                                 |
| Reports                     | `/reports/fleet-days`, `/reports/vehicle-days`                                | `FleetDayOut`, `VehicleDaysOut`; 1–31 days, optional `to`, vehicle cursor `after_plate`; money remains null when hidden             |
| Team                        | `/team/members`, `/team/invites`                                              | `MemberOut` includes `phone` and `since`; no fabricated version/status. Invites include expiry and vehicle scope                    |
| Customer accounts           | `/staff/fleets`                                                               | `FleetOut` includes kind, status, owner reference and creation time; no invented package, contact or vehicle-count fields           |
| Staff/technician identities | `/staff/users`                                                                | `UsersOut`, filtered by kind; authentication-setup flags are booleans, never passwords/TOTP seeds                                   |
| Tracker inventory           | `/staff/devices`, `/staff/devices/rejected`, `/staff/devices/{imei}/commands` | `TrackerOut`, rejected attempts and masked command history; includes SIM attestation and commissioning metadata                     |
| Account                     | `/me`, `/me/profile`, `/sessions`                                             | Identity/permissions, profile, membership, trusted-until and session metadata; existing single-session revocation remains available |

The binding map is reconciled against generated route methods and path templates. Served queries and mutation bodies validate against generated schemas, including unknown-property rejection. The BFF refuses proposed bindings. A UUID in a route or tenant header never grants authority; API/database checks remain mandatory.

Bounded list reads return local `boundedPage` presentation metadata, with `next_cursor: null`. This does not add a cursor to the backend or claim a full fleet count. Search narrows capped results. Vehicle-day reporting uses the real cursor and anchors subsequent pages to the date returned by the server.

## Existing API commands not expanded in this redesign

The API also serves user/fleet onboarding and status, vehicle create/edit/status/tracker changes, team invites/membership changes, phone changes, step-up, support grants and CSV export. This delivery adds missing read details and preserves existing session actions. It does not add every administrative mutation or a CSV streaming/download boundary. Several writable aggregates do not yet expose expected versions; see the separate API review before adding stale-sensitive edits.

## Unserved workflow families

The reviewed composition root has no routers for positions, zones, trips, payments/cash, installation/evidence, billing packages or audit. Their development sample screens remain explicitly synthetic. Live navigation omits them, and direct access shows unavailability instead of performing a proposed business request. The dashboard location panel states that its feed is not connected. Alerts are now served and use normal loading, error and empty states.

The installer sample must not be promoted to live simply by exposing a database photo-recording method. It needs a protected image-processing/storage boundary and activation checks; the frontend cannot supply trusted checks or private-storage metadata on the server's behalf.

## Safety and release work

Opaque access/refresh/device tokens are never decoded as JWTs. Web tokens stay in encrypted HttpOnly cookies. Native credentials use SecureStore. Mutations require origin/client checks in the BFF, requests have deadlines, and writes are not automatically retried. Unknown write outcomes require reloading authoritative state.

Browser fixtures validate UI behavior with the published projections; they are separate from the backend test suite using real disposable PostgreSQL. Live SMS/M-Pesa, tracker behavior, camera/GPS/secure-storage behavior, pinning, PIN/biometric lock and sensitive-screen capture controls still require their dedicated integration and device checks. Unimplemented controls are release blockers, not guarantees supplied by the current TypeScript checks.
