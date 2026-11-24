# Safaricom IoT SIM data balance: cost and requirements

The user asked what a real data-balance lookup through Safaricom's IoT SIM API (Daraja) costs and needs. Research note
only, 2026-11-12 (adapters-7). Nothing about Rada or the user was sent anywhere.

## Short answer

- **No public price.** No per-call price for the IoT SIM API is published anywhere we could read. Safaricom's public
  Daraja portal documents the M-Pesa APIs, and the IoT SIM API is not among them.
- **No documented data-balance call.** The IoT SIM operations known from two community SDKs are: list SIMs, lifecycle
  status, customer info, activation and activation trends, rename, location, suspend or unsuspend, SMS messaging, and
  IMSI and SIM-swap checks. None returns a data balance or usage.
- **Daraja's "Account Balance" is not it.** That API returns an M-Pesa shortcode's money balance, not a SIM's data.
- **The access model is an enterprise account.** The SDKs call the IoT API with its own API key (`x-api-key`) plus a
  bearer token. Requests carry a `vpnGroup` and a `username`, which points to SIMs held on a corporate IoT/M2M plan in
  Safaricom's SIM portal, not retail prepaid lines. In the sandbox, SIM lookups typically return 410 or 404, so it
  cannot be tried without real access.

## What to ask Safaricom (account manager, Safaricom Business / IoT)

1. Can our tracker SIMs move to an IoT/M2M corporate plan in the IoT SIM portal? What does that cost per SIM per
   month, and is there a minimum line count?
2. Does the IoT SIM portal API expose a data balance or usage per SIM? Which endpoint and fields?
3. Is the API priced per call, bundled with the plan, or free? Are there rate limits?
4. What approval and onboarding does it take (contract, KYC, IP allowlisting, a go-live review like Daraja's)?
5. Can a pooled data bundle replace per-SIM balance checks altogether? Then the question becomes pool usage, not
   per-SIM balance.

## Until then

The SIM check already built (`devices.attest_sim`, ICCID per session) keeps working on retail SIMs. A data-balance
feature waits on Safaricom's answers above. Build nothing against the unofficial SDK shapes: their paths are
unpublished and could change without notice.

## Sources

- [StatumKE safaricom-daraja-php-sdk (IoT SIM portal DTOs, sandbox notes)](https://github.com/StatumKE/safaricom-daraja-php-sdk)
- [StatumKE API reference, SIM Portal DTOs](https://github.com/StatumKE/safaricom-daraja-php-sdk/blob/master/docs/api-reference.md)
- [JoseModi97 safaricom-daraja-dotnet (separate IoT package, "not part of Safaricom's public Daraja documentation")](https://github.com/JoseModi97/safaricom-daraja-dotnet)
- [M-Pesa Account Balance API description (shortcode balance)](https://apis.io/apis/mpesa/mpesa-account-balance-api/)
- [Safaricom developer portal](https://developer.safaricom.co.ke/)
