# Client security contract

Rules every Rada client (Fundi app, owner mobile app, owner web app, office console) follows. The server
enforces what it can (see `interfaces.md`); this file covers what only the client can do. A client is not
accepted into a release without the checklist in section 6 passing.

## 1. Tokens and storage

- Access token in memory only. Refresh token and device secret in the platform keystore: Android Keystore
  backed `EncryptedSharedPreferences` or a Keystore-wrapped key; iOS Keychain with
  `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`. Never `SharedPreferences`, `UserDefaults`, SQLite, files,
  `localStorage` or `sessionStorage`.
- Android `android:allowBackup="false"` and `android:fullBackupContent` excluding the app data; iOS files
  marked excluded from backup.
- Refresh rotation: send the current refresh token once, store the new pair before using it, never retry a
  refresh with the old token (the server treats that as reuse and revokes the session). On any 401 from
  `/auth/refresh`, wipe tokens and show sign-in.
- Web: the access token lives in memory; the refresh token in an `HttpOnly; Secure; SameSite=Strict` cookie
  scoped to `/auth/refresh` once the web client exists; until then the web client is a native wrapper.

## 2. PIN, biometrics and lock

- Mobile apps unlock with a 6-digit PIN or biometrics. The PIN never leaves the device and is never sent to
  the server; it protects the local key that wraps the refresh token.
- Lock after 5 minutes in the background. Five wrong PINs: wipe tokens locally, call
  `POST /auth/pin/lockout` with the device secret, show sign-in with a fresh OTP.
- Technicians: one registered phone. A new phone needs approval in the office console; the old phone is
  signed out by the server.

## 3. Network

- TLS only; HTTP cleartext disabled in the manifest (`usesCleartextTraffic=false`, ATS on).
- Certificate pinning to the Rada leaf and intermediate public keys with a backup pin and a 30-day expiry
  check in the app update flow; pin failure shows an error and never falls back to an unpinned connection.
- Every request carries `Authorization: Bearer`, `X-Rada-Tenant` when the user has several tenants, and
  `X-Device-Id` on mobile. Never put tokens in URLs.
- Treat 429 by honouring `Retry-After`; never hammer.

## 4. Data on the device and in the open

- No PII, tokens, codes or plates in logs, crash reports, analytics or the clipboard. Crash reporting scrubs
  headers and bodies.
- Screenshots disabled on the money screens (`FLAG_SECURE`, iOS screen capture notice). Sign-in, the lock
  screen and Account allow screenshots, so users can capture them for help (user decision, 2026-11-23).
- Offline install queue (Fundi): each queued action carries an idempotency key and the device id; the queue is
  stored encrypted and signed with a key in the Keystore; the server rejects a replayed key.
- Cached fleet data is encrypted and dropped on sign-out and on lockout.

## 5. Web app and console (later)

- `Content-Security-Policy: default-src 'self'; connect-src 'self' https://api.rada.priori.co.ke;
  frame-ancestors 'none'; object-src 'none'`; no inline scripts.
- CORS on the API allows only the exact app origins, with credentials only for the refresh cookie path.
- Trusted browser: the user opts in at sign-in; the server issues a 30-day session; the app shows the
  trusted-until date in the sessions list and offers "sign out everywhere".
- Step-up on the web is an SMS code; the app never caches it.

## 6. Release checklist

- [ ] Tokens only in Keystore or Keychain; backup disabled; verified with an unencrypted backup attempt.
- [ ] PIN lockout wipes tokens and calls the lockout endpoint (automated UI test).
- [ ] Pinning enabled and the unpinned fallback absent (proxy test fails to connect).
- [ ] No token, phone, plate or code in logs (log grep in CI on the test run).
- [ ] Refresh rotation test: a replayed refresh signs the user out.
- [ ] Clipboard and screenshot restrictions on sensitive screens.
- [ ] Offline queue replay test: the same action twice applies once.
