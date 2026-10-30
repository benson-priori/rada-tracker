# Frontend operation

## Release prerequisites

Use Node 24 and install the committed dependency graph with `npm ci`. Run `npm run verify:release` for source checks, typechecks, unit/browser tests, web production builds, mobile exports and the high-severity dependency gate. The upstream low-severity deepmerge advisory remains documented. Native device and live-provider acceptance remain separate release gates.

Both native hosts and shared controls resolve one SDK-compatible safe-area module.
The tooling tests check actual resolution through the hosts, UI and navigation.
Run `npx expo-doctor@1.21.5` in each native host for config and dependency health;
on managed cloud Node 24, set `NODE_USE_ENV_PROXY=1` to use the configured proxy.
Do not disable TLS verification or remove the proxy to run this check.

Deploy owner and office as separate Next.js services, preferably on separate origins. Their default ports are 3000 and 3001. Build and run each workspace with its server environment supplied. A Node runtime is required; the BFF cannot be deployed as a static export. Source packages are transpiled by the app build. Do not deploy the original HTML prototypes as authenticated applications.

## Configuration

| Variable                   | Scope        | Requirement                                                               |
| -------------------------- | ------------ | ------------------------------------------------------------------------- |
| `RADA_API_BASE_URL`        | Web server   | Absolute HTTPS API base; fixed by deployment, never supplied by a request |
| `RADA_WEB_ORIGIN`          | Web server   | Exact public origin without trailing slash; unique per deployed app       |
| `RADA_SESSION_KEY`         | Web server   | Unique random 32-byte secret encoded as 64 hex characters                 |
| `NEXT_PUBLIC_DATA_MODE`    | Web build    | `live` when connecting the API; explicit `demo` is rejected in production |
| `EXPO_PUBLIC_API_BASE_URL` | Native build | Public HTTPS API origin, without credentials or secret query parameters   |

Next instrumentation checks server configuration at startup for production/live operation. It never runs migrations or creates backend state. Every BFF request also validates configuration. Development sample mode does not require API secrets. Native release startup fails closed if its API URL is missing.

Keep web server secrets in the deployment secret store. Never expose the cookie key or backend credentials through `NEXT_PUBLIC_*`, `EXPO_PUBLIC_*`, source control, frontend assets or logs. Each environment has its own key. Web replicas in the same deployment must share the current key and configuration.

## Traffic and HTTP controls

Terminate TLS at a controlled ingress. Trust proxy headers only from configured ingress peers. The BFF does not copy browser `X-Real-IP` or `X-Forwarded-For` into backend calls. The supplied backend trusts `X-Real-IP` only from configured proxies; agree a verified client-IP propagation design before relying on per-client IP budgets through the BFF. Otherwise, backend IP limits see the BFF peer, while user/session/tenant/device limits remain backend concerns.

Apply endpoint-appropriate ingress limits, connection/body deadlines and origin restrictions. Preserve the backend's principal budgets and rate limits. Frontend pending buttons and local validation are UX controls, not abuse prevention or authorization.

Production HTML has a fresh nonce CSP, with no production `unsafe-eval` or `unsafe-inline` policy. Requests are dynamic so a nonce is not cached across pages. Web headers include nosniff, DENY framing, restrictive permissions, same-origin opener policy and HSTS over the production deployment. Verify the final headers after ingress/CDN processing and test hydration/navigation under the deployed CSP. Do not relax the policy broadly to hide a rendering issue.

BFF responses use no-store. Do not cache authenticated HTML, `/api/auth/*`, `/api/rada/*` or responses that set cookies in a shared cache. Native bundles must point to the correct environment; only public configuration belongs in the bundle.

## Health and readiness

| Endpoint            | Meaning                              | Limit                                                   |
| ------------------- | ------------------------------------ | ------------------------------------------------------- |
| `/api/health/live`  | The web process can answer a request | Does not imply API availability                         |
| `/api/health/ready` | Required web configuration validates | Does not check backend dependencies or functional login |

Use a separate API health/readiness probe and a disposable-account synthetic journey once those environments are available. Do not call business mutations as a load-balancer health check. Configuration failure returns 503 readiness and prevents normal production startup.

## Observability

Structured BFF events are `bff.request_completed`, `bff.request_failed` and `bff.upstream_response`. Fields contain a fixed event/group, safe local/upstream references, status, duration and bounded error code. They exclude bodies, passwords, OTPs, bearer tokens, cookies, phone numbers, IMEIs, location coordinates and raw URLs. Configure restricted log access and retention in the deployment platform.

The optional UI recorder accepts only event/area enums, HTTP status and bounded duration. No client analytics sink or crash service is configured. Configure an approved sink explicitly and preserve redaction before adding one. A recorder failure cannot interrupt a user operation.

Collect request count/error/latency by fixed route group, upstream latency and timeout rate, 401/403/429 rates, malformed-response counts, refresh uncertainty and native evidence cleanup failures. Do not add high-cardinality identifiers as metric labels.

Suggested initial alerts are sustained BFF 5xx/timeouts, a readiness failure, a spike in refresh failures, CSP violations in deployment smoke tests, repeated malformed API responses and sustained 429 rates. Set numeric SLOs and thresholds after representative staging measurements; none are claimed from the local tests.

## Failure handling

| Dependency or action          | Deadline / retry                                | Recovery                                                             |
| ----------------------------- | ----------------------------------------------- | -------------------------------------------------------------------- |
| Shared HTTP                   | 15 seconds by default; BFF upstream 12 seconds  | Caller cancellation and local error state                            |
| BFF incoming JSON             | 16 KiB, 10-second read deadline                 | Reject oversized or stalled request                                  |
| JSON API response             | 2 MiB streamed limit when streams are available | Reject malformed/oversized data before rendering                     |
| Trip CSV                      | 8 MiB; shared HTTP deadlines and cancellation   | No partial file; select a shorter period after a size-limit error    |
| Read after expired web access | One coordinated refresh, then one read          | Reauthenticate if coordination or refresh fails                      |
| Rotating refresh              | Never replay automatically                      | Clear unusable local credentials on invalid/uncertain rotation       |
| Cash write                    | No automatic retry; server version retained     | Reload after 409 or unknown outcome                                  |
| Job command / upload          | No automatic retry                              | Reload job, checks and photos before another write after uncertainty |
| Foreground phone fix          | 20-second acquisition deadline                  | Remove subscription and allow an explicit retry                      |
| Sign-out                      | Lock locally before revocation                  | Retry while locked until confirmed/revoked response                  |

Client cancellation cannot undo a request already accepted by the API. The backend must implement atomicity, version checks and operation-specific idempotency. UI state is never evidence that a financial or activation operation committed.

## Key rotation and rollback

Changing `RADA_SESSION_KEY` invalidates existing web cookies and requires sign-in. The current implementation does not accept an old key during a transition. Deploy key changes consistently across replicas. Cookie-key rotation does not revoke API sessions; coordinate backend revocation when required by the incident.

Keep the previous verified app artifact and its compatible non-secret configuration. Roll back app code only after checking API compatibility; never roll back authoritative backend state through the frontend. On a contract mismatch, keep failure states visible and restore a compatible client/API pair instead of rendering malformed data.

For native releases, verify Android/iOS signing, backup behavior, secure-storage access, permissions, resume/logout, evidence cleanup and screenshots/recording policy on physical devices. The privacy loading overlay is not proof of OS-level screenshot protection. Device attestation, certificate-pinning policy, push and biometric/PIN controls are not implemented by this checkpoint.
