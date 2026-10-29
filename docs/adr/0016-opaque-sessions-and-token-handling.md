# ADR-0016: Opaque sessions and token handling

## Status

Accepted (track C, 2026-10-16). Refines plan ADR-003.

## Context

Plan ADR-003 chose opaque server-side session tokens over JWT. This record pins the concrete rules the
identity module and every client follow: token format, hashing, lifetimes, rotation, device binding and
step-up binding. The adversary that drives the numbers is A1 (automated large-scale scanning with long latent
access) from `docs/security/threat-model.md`; the user populations are owners and technicians on phones with
intermittent connectivity, and staff on laptops.

## Decision

1. **Format.** Every secret the server issues is `rada_<kind>_<base64url of 32 random bytes>` with kinds
   `at` (access), `rt` (refresh), `lt` (staff pending login, 2 minutes), `ds` (mobile device secret). The
   prefix lets gitleaks and log scrubbers recognise a leaked token; the body is 256 bits from `secrets`.
2. **Storage.** The server stores only `sha256(token)` as hex and looks sessions up by that hash. No pepper
   is needed at 256 bits of entropy; no comparison of secrets happens outside a hash lookup except the device
   secret and webhook secrets, which use `hmac.compare_digest`.
3. **Lifetimes.** Access tokens live 15 minutes. Refresh tokens rotate on every use (the new refresh token
   replaces the old; the old hash is kept as `previous_refresh_hash`). Presenting a previous refresh token
   again is reuse detection: the whole session is revoked and an audit row and a `security.alert` event are
   written. Idle timeout (measured from `last_seen`) and absolute lifetime (from creation) are both enforced:

   | Session kind | Idle | Absolute |
   |---|---|---|
   | web, untrusted browser | 30 minutes | 12 hours |
   | web, trusted browser | 30 days | 30 days |
   | mobile (device bound) | 30 days | 90 days |
   | staff | 15 minutes | 12 hours |

4. **Device binding.** A mobile session is created against a registered device and its refresh requires the
   device secret in `X-Device-Secret`; a leaked refresh token alone cannot mint access tokens. After five wrong
   PINs the app wipes its tokens and calls `POST /auth/pin/lockout` with the device secret, which revokes every
   session of that device server-side.
5. **Step-up.** Grants last 5 minutes and are bound to the session id; revoking a session deletes its grants;
   revoke-all also deletes pending staff logins.
6. **Transport.** Tokens travel only in `Authorization: Bearer`; every API response carries
   `Cache-Control: no-store`; tokens never appear in URLs, logs or error bodies.
7. **Tenant selection.** A session has no fixed tenant. The client names the active tenant in `X-Rada-Tenant`;
   the API validates it against the memberships returned with the actor and the procedure re-checks
   membership. With exactly one membership the header is optional.
8. **Client IP.** `X-Real-IP` is honoured only when the TCP peer is in `RADA_API_TRUSTED_PROXIES`; otherwise
   the peer address is the client IP. Rate-limit keys, login events and detection use that value.

## Why not JWT

A JWT cannot be revoked without a denylist lookup, which is the same database round trip an opaque token
costs; every request already needs the memberships and step-up state for authorization, so statelessness buys
nothing here. Opaque tokens remove algorithm confusion, `alg=none`, key rotation, claim validation and the
temptation to trust claims client-side (the secure-coding gate skills on JWT and OAuth2 were read as
checklists; their attack classes do not apply to a random string). OAuth 2.1 practices that do carry over are
adopted: refresh rotation with reuse detection, short access lifetimes, sender constraints (the device secret
stands in for DPoP until a signing key on the device is worth the complexity).

## Alternatives considered

- JWT access tokens with a short expiry plus a revocation list: rejected, no benefit, more attack surface.
- Cookies for the web client: deferred; the API serves native apps first, and a browser client can keep the
  refresh token in an `HttpOnly` cookie later without changing the server contract.
- A fixed tenant per session: rejected because SACCO member owners also own single-vehicle tenants and switch
  between them; a validated header is simpler than re-login.

## Consequences

- One indexed lookup per request (`session_get_actor`) that also bumps `last_seen`; the DB session is asked
  to keep it under a millisecond.
- Clients must implement refresh rotation correctly; a client that retries a failed refresh with the old
  token logs itself out (by design). The client contract documents the retry rule.
- Reuse detection produces a false positive when a refresh response is lost in transit; the user signs in
  again. Accepted.

## Fool pass

Challenged: "rotation without reuse detection is theatre" (added family revocation); "a leaked mobile refresh
token is a 90-day key" (added the device secret); "idle timeout alone lets a trusted browser live forever"
(added absolute lifetimes); "the tenant header is a BOLA vector" (validated against memberships and re-checked
in the procedure, cross-tenant ids give 404). Unchanged after challenge: no pepper on token hashes.
