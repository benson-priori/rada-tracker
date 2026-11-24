# Teltonika FMB140/FMB150 over TLS

Researched 2026-11-12 (adapters-7). The Teltonika wiki sits behind a bot check that refused automated reads, so the
facts below come from search-result extracts of the wiki, the flespi guide and the GpsGate guide. Confirm the marked
items on one bench tracker before any fleet change.

## What the tracker needs

- **Firmware:** TLS/DTLS arrived in the 03.27.xx line for FMB1YX (FMB140, FMB150) and the other FMB families. The
  wiki names 03.27.02, flespi says 03.27.00 or later. The current FMB140 release is 04.02.00.Rev.05 (2026-02-01).
  Read each tracker's version (`getver`) before planning; anything older needs a FOTA update first.
- **TLS versions:** 1.1 and 1.2. No TLS 1.3.
- **Trust:** the tracker checks the server's certificate against a CA certificate uploaded to it. The documented path
  is a private CA: Teltonika's own guide makes a self-signed CA with OpenSSL, and flespi uses easy-rsa. The handshake
  is closed when the certificates do not match. Not documented: whether it also trusts public CAs (assume not), and
  whether it checks the host name (put the dialled name in the SAN anyway).
- **Client certificate:** none of the guides uses one. TLS here authenticates the server only. The tracker still
  proves itself with its IMEI, as on the plain port.
- **Upload:** in Teltonika Configurator, **Security tab → Certificates → Upload**. The CA file must be named
  `root.pem` (PEM). This needs a cable session or FOTA WEB per tracker, so rotating the CA is costly.
- **Device setting:** in **GPRS → Server settings**, set Domain, Port, Protocol `TCP` and **TLS Encryption:
  TLS/DTLS**, then save and reboot. Main and backup servers are set separately.
- **Port and protocol:** providers run TLS on its own port (GpsGate's example uses 12052, flespi uses a TLS channel).
  The payload inside is the same Codec 8/8E stream, so the same listener code serves both ports.
- **Ciphers:** no published list. The FMB stack is believed to be mbedTLS, but that is unconfirmed.

## What Rada has (built 2026-11-12, off by default)

- `rada/devices/tls.py`: an optional second listener port, set by `RADA_LISTENER_TLS_PORT`,
  `RADA_LISTENER_TLS_CERT_FILE` and `RADA_LISTENER_TLS_KEY_FILE` (PEM paths, never PEM text in the env file).
  Policy: TLS 1.2 minimum (TLS 1.3 allowed), ECDHE with AES-GCM or ChaCha20 only, no compression, no renegotiation,
  and the handshake timeout from `RADA_LISTENER_HANDSHAKE_SECONDS`.
- The listener refuses a half-set config. So does the env check (`radactl` env check, `rada-listener` unit), which
  names the missing key and never prints values. A missing or unreadable file, or a key that does not match its
  certificate, fails at start and names the setting.
- Tests (`tests/devices/test_tls.py`) generate the key and certificate in memory at test time. No key is stored in
  the repo. They check Codec 8 over TLS reaching the same listener, a TLS 1.1 client being refused, and a plain
  client on the TLS port being refused.
- Wired in: `Listener.start()` opens the TLS port before the plain one, so a bad cert or key stops start-up with no
  port open; `close()` closes both, and `/readyz` fails if either port stops. No tracker is switched, and plain 5027
  is unchanged while the three settings are unset.

## Risks to settle on the bench

1. **Cipher overlap.** If the device's TLS 1.2 build lacks ECDHE-AEAD suites, the handshake fails. Bench-test one
   tracker first. If it fails, widen only to the suites the device offers (read them from a capture of its
   ClientHello) and record why.
2. **Key type.** Start with an RSA 2048 server key, which embedded stacks support most widely. Try ECDSA P-256 only if
   the device accepts it.
3. **Validity and clock.** It is not documented whether the device checks expiry against its GNSS clock. Give the
   private CA a long life (10 years). Renew the server certificate on the droplet without touching trackers.
4. **Data cost.** Each new session pays a TLS handshake of a few KB. Sessions are long (600 s idle), so the cost is
   small, but measure it on the bench SIM.
5. **Handshake failures are counted by difference.** asyncio drops a failed handshake silently, so the listener
   counts `rada_listener_stat{key="tls_accepted"}` and `{key="tls_established"}`; failures are the gap between them.

## Rollout (when the user decides)

1. Make the private CA offline, outside the repo. The CA key never goes on the droplet.
2. Issue a server certificate (SAN = the name trackers dial) and its key. Install both on the droplet, readable only
   by the listener's user (0600).
3. Set the three env keys, open the TLS port in the DigitalOcean firewall and nftables, and restart `rada-listener`.
   Plain 5027 keeps serving every other tracker.
4. Bench tracker: upload `root.pem`, set TLS Encryption on the main server only, keep the backup server on plain
   5027, then reboot and watch it come online.
5. Undo: clear the three keys and restart. On the tracker, set TLS Encryption back to None.

## Sources

- [Teltonika wiki: FMB GPRS settings (TLS for main and backup server)](https://wiki.teltonika-gps.com/view/FMB003_GPRS_settings)
- [Teltonika wiki: FMB910 GPRS settings (certificate and encrypted-records guide)](https://wiki.teltonika-gps.com/view/FMB910_GPRS_settings)
- [Teltonika: FMBXXX TLS/DTLS encryption configuration v0.3 (PDF)](https://wiki.teltonika-gps.com/images/a/a3/FMBXXX_TLSDTLS_encryption_configuration_v0.3.pdf)
- [Teltonika wiki: TLS/DTLS encryption functionality](https://wiki.teltonika-gps.com/view/TLS/DTLS_encryption_functionality)
- [Teltonika wiki: Creating self-signed CA certificates and keys using OpenSSL](https://wiki.teltonika-gps.com/view/Creating_self-signed_CA_certificates_and_keys_using_OpenSSL)
- [Teltonika wiki: FMB140 firmware changelog](https://wiki.teltonika-gps.com/view/FMB140_Firmware_Changelog)
- [flespi: TLS traffic encryption between Teltonika devices and flespi (2021-04-20)](https://flespi.com/blog/teltonika-tls-encryption)
- [GpsGate: Teltonika, how to connect with TLS](https://support.gpsgate.com/hc/en-us/articles/13493994321948-Teltonika-how-to-connect-with-TLS)
