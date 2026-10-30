# Sprint 6: accounts and sessions

Assets: profile data, active sign-ins and device trust. Threats: another user's
session ID, stale reads, uncertain revocations, untrusted labels and a user without
business permissions. Boundaries: browser/BFF/API, native/API and API/database.
The API selects sessions by the authenticated user; UI selection grants no access.

The typed identity port uses generated profile/session contracts. Hosts inject
only the required reads and revoke callback into platform-specific account UI.
Web and native share contracts, never screen state. Account access requires
authentication rather than a business permission.

| Operation               | Invariant / failure                                                                                           | Recovery                                                |
| ----------------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| Reads                   | Loading/error never appears as an empty account; abort on unmount                                             | Reload; native also reloads on foreground               |
| Revoke another session  | Name the device and consequence; prevent duplicate submissions and pending dismissal; protect current session | Device can sign in again                                |
| Failed/uncertain revoke | Never claim success or replay; block further revokes until a fresh list succeeds                              | Reload authoritative state, retaining support reference |
| User/tenant change      | Key private views by context and discard selection                                                            | Unmount cancels reads                                   |

Current-session sign-out uses the existing locked logout flow. Global revocation
needs a dedicated cookie/native-vault reconciliation flow and remains deferred.
Revocation invalidates an identified session; no optimistic version is invented.
No API or database changes are needed.

Browser tests cover business-permission-free account access, details, loading,
errors, empty lists, escaped labels, confirmations, duplicate submission, failed
reload and unknown outcomes. Actual BFF cases check cookie authentication, origin
rejection and strict empty bodies. Native typechecks/platform exports establish
composition only; physical-device behavior remains unverified.
