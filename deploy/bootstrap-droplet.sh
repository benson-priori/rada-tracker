#!/usr/bin/env bash
# Bootstrap an Ubuntu 24.04 (or 22.04) droplet for Rada. Idempotent: re-running converges to the same state.
#
# Before running: create /etc/rada/env from deploy/env.example (root:root 0600).
#
#   sudo deploy/bootstrap-droplet.sh
#
# Profiles (RADA_BOOTSTRAP_PROFILE in the env file):
#   full     a dedicated Rada droplet: base packages, Python 3.13 (deadsnakes, key pinned), Caddy (Cloudsmith,
#            key checked), Grafana Alloy (apt.grafana.com, key checked), rada user and directories, SSH hardening,
#            journald retention, unattended upgrades with a nightly reboot window, dnsmasq as the only resolver
#            feeding nftables sets, the nftables default-deny egress ruleset, the rada-egress helper, Caddy and
#            Alloy configuration, optional geoipupdate and Docker for Nominatim.
#   minimal  a shared host (another application already serves 80/443, or the firewall and reboot policy would
#            affect other tenants): only base packages, Python 3.13, the rada user and directories, and the local
#            PostgreSQL when RADA_LOCAL_POSTGRES=1. Nothing that listens on 80/443, no firewall, no resolver
#            change, no sshd change, no automatic reboot. Use this for the first test drive on the existing droplet.
# With RADA_LOCAL_POSTGRES=1 either profile runs deploy/local-postgres.sh first. The script never deploys
# application code: deploy.sh does that.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE=/etc/rada/env
DEADSNAKES_FPR="F23C5A6CF475977595C89F51BA6932366A755776"

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*"; exit 1; }
has_word() { awk -v want="$1" '{for (i = 1; i <= NF; i++) if ($i == want) found = 1} END {exit !found}'; }

[ "$(id -u)" = 0 ] || die "run as root"
# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}:${VERSION_ID:-}" in
  ubuntu:24.04 | ubuntu:22.04) ;;
  *) die "this script targets Ubuntu 24.04 or 22.04 (found ${PRETTY_NAME:-unknown})" ;;
esac
CODENAME="${UBUNTU_CODENAME:-noble}"
[ -f "$ENV_FILE" ] || die "create $ENV_FILE from deploy/env.example first"
chown root:root "$ENV_FILE"
chmod 0600 "$ENV_FILE"
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
export DEBIAN_FRONTEND=noninteractive
PROFILE="${RADA_BOOTSTRAP_PROFILE:-full}"
case "$PROFILE" in full | minimal) ;; *) die "RADA_BOOTSTRAP_PROFILE must be full or minimal" ;; esac
log "bootstrap profile: $PROFILE on ${PRETTY_NAME}"

if [ "$PROFILE" = full ]; then
  [ -s /root/.ssh/authorized_keys ] || die "/root/.ssh/authorized_keys is empty; add a key before disabling password login"
  if systemctl is-active --quiet tailscaled 2>/dev/null || systemctl is-enabled --quiet tailscaled 2>/dev/null; then
    [ "${RADA_TAILSCALE_FIREWALL_TRIAL:-0}" = 1 ] \
      || die "tailscaled is on this host and the full profile's firewall is not yet proven to keep a host on the tailnet; use RADA_BOOTSTRAP_PROFILE=minimal, or prove it on a scratch droplet with RADA_TAILSCALE_FIREWALL_TRIAL=1 (docs/runbooks/host-hardening-trial.md)"
    log "tailnet firewall trial: the rules revert after 3 minutes unless confirmed from a new tailnet session"
  fi
  NTP_USER=""
  for daemon in systemd-timesyncd:systemd-timesync chrony:_chrony ntpsec:ntpsec ntp:ntp; do
    if systemctl is-active --quiet "${daemon%%:*}" 2>/dev/null && getent passwd "${daemon##*:}" >/dev/null; then
      NTP_USER="${daemon##*:}"
      break
    fi
  done
  [ -n "$NTP_USER" ] || die "no time daemon is running (systemd-timesyncd, chrony, ntpsec or ntp); the firewall admits NTP only from its user"
fi

add_key_from_keyserver() {
  local fpr="$1" out="$2"
  if [ ! -s "$out" ]; then
    gpg --no-default-keyring --keyring "/tmp/kr-$$.gpg" --keyserver hkps://keyserver.ubuntu.com --recv-keys "$fpr"
    gpg --no-default-keyring --keyring "/tmp/kr-$$.gpg" --export "$fpr" > "$out"
    rm -f "/tmp/kr-$$.gpg" "/tmp/kr-$$.gpg~"
  fi
  gpg --show-keys --with-colons "$out" | awk -F: -v want="$fpr" '$1 == "fpr" && $10 == want {found = 1} END {exit !found}' \
    || die "key fingerprint mismatch for $out"
}

add_key_from_url() {
  local url="$1" out="$2" expected="${3:-}" fpr
  if [ ! -s "$out" ]; then
    curl -1sLf "$url" | gpg --dearmor -o "$out"
  fi
  fpr="$(gpg --show-keys --with-colons "$out" | awk -F: '$1 == "fpr" && fpr == "" {fpr = $10} END {print fpr}')"
  if [ -n "$expected" ]; then
    [ "$fpr" = "$expected" ] || die "key fingerprint mismatch for $out: got $fpr, expected $expected"
  else
    log "NOTE: $out fingerprint is $fpr; after checking it against the vendor's documentation, pin it in $ENV_FILE"
  fi
}

log "base packages"
apt-get update -q
apt-get install -y -q --no-install-recommends ca-certificates curl gnupg git jq
install -d -m 0755 /etc/apt/keyrings

log "python 3.13 from deadsnakes (fingerprint pinned)"
add_key_from_keyserver "$DEADSNAKES_FPR" /etc/apt/keyrings/deadsnakes.gpg
printf 'deb [signed-by=/etc/apt/keyrings/deadsnakes.gpg] https://ppa.launchpadcontent.net/deadsnakes/ppa/ubuntu %s main\n' "$CODENAME" > /etc/apt/sources.list.d/deadsnakes.list
apt-get update -q
apt-get install -y -q --no-install-recommends python3.13 python3.13-venv

log "rada user and directories"
id rada >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /opt/rada --shell /usr/sbin/nologin rada
install -d -m 0755 /opt/rada /opt/rada/releases /etc/rada
install -d -m 0750 -o rada -g rada /var/backups/rada

if [ "${RADA_LOCAL_POSTGRES:-0}" = 1 ]; then
  log "local postgres requested (RADA_LOCAL_POSTGRES=1)"
  bash "$HERE/local-postgres.sh"
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

if [ "$PROFILE" = minimal ]; then
  cat <<CHECKLIST

Minimal bootstrap complete (shared host). Not installed on purpose: Caddy, nftables, dnsmasq, Alloy, SSH and
journald changes, unattended upgrades. Next:
  1. deploy/deploy.sh <label>   (RADA_SOURCE_DIR or RADA_REPO from $ENV_FILE)
  2. deploy/deploy.sh health
  3. Put $ENV_FILE into the break-glass kit.
CHECKLIST
  exit 0
fi

SSH_PORT="${RADA_SSH_PORT:-22}"
API_HOSTNAME="${RADA_API_HOSTNAME:-api.radatrack.veripay.ke}"
UPSTREAM_DNS="${RADA_UPSTREAM_DNS:-67.207.67.2,67.207.67.3}"
DNS1="${UPSTREAM_DNS%%,*}"
DNS2="${UPSTREAM_DNS##*,}"
OWNER_DSN="${RADA_DB_OWNER_DSN:?RADA_DB_OWNER_DSN must be set in $ENV_FILE}"
DB_HOSTPORT="${OWNER_DSN#*@}"
DB_HOSTPORT="${DB_HOSTPORT%%/*}"
DB_HOSTPORT="${DB_HOSTPORT%%\?*}"
DB_HOST="${DB_HOSTPORT%%:*}"
DB_PORT="${DB_HOSTPORT##*:}"
[ "$DB_PORT" = "$DB_HOST" ] && DB_PORT=5432
if [[ $DB_HOST =~ ^[0-9.]*$ ]]; then DB_HOST="db.invalid"; fi
SENTRY_HOST=""
if [ -n "${RADA_SENTRY_DSN:-}" ]; then SENTRY_HOST="${RADA_SENTRY_DSN#*@}"; SENTRY_HOST="${SENTRY_HOST%%/*}"; fi
GRAFANA_HOST=""
if [ -n "${GRAFANA_REMOTE_WRITE_URL:-}" ]; then GRAFANA_HOST="${GRAFANA_REMOTE_WRITE_URL#*://}"; GRAFANA_HOST="${GRAFANA_HOST%%/*}"; fi
HC_HOST="${RADA_HEALTHCHECKS_BASE_URL:-https://hc-ping.com}"
HC_HOST="${HC_HOST#*://}"; HC_HOST="${HC_HOST%%/*}"
GEOCODER_HOST="geocoder.invalid"
if [ "${RADA_GEOCODER:-}" = google ]; then GEOCODER_HOST="maps.googleapis.com"; fi
SES_HOST="ses.invalid"
if [ "${RADA_EMAIL_GATEWAY:-}" = ses ]; then SES_HOST="email.${RADA_AWS_REGION:-eu-west-1}.amazonaws.com"; fi
SPACES_HOST=""
if [ -n "${RADA_BACKUP_REMOTE:-}" ] && [ -f /root/.config/rclone/rclone.conf ]; then
  SPACES_HOST="$(sed -n 's/^endpoint *= *//p' /root/.config/rclone/rclone.conf | head -1 | sed 's#^https\?://##; s#/.*##')"
fi

log "full profile packages"
apt-get install -y -q --no-install-recommends nftables dnsmasq unattended-upgrades openssh-server rclone age postgresql-client-16

log "caddy from cloudsmith (pin CADDY_STABLE_KEY_FPR in $ENV_FILE once verified)"
add_key_from_url https://dl.cloudsmith.io/public/caddy/stable/gpg.key /etc/apt/keyrings/caddy-stable.gpg "${CADDY_STABLE_KEY_FPR:-}"
printf 'deb [signed-by=/etc/apt/keyrings/caddy-stable.gpg] https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main\n' > /etc/apt/sources.list.d/caddy-stable.list

log "grafana alloy from apt.grafana.com (pin GRAFANA_KEY_FPR in $ENV_FILE once verified)"
add_key_from_url https://apt.grafana.com/gpg.key /etc/apt/keyrings/grafana.gpg "${GRAFANA_KEY_FPR:-}"
printf 'deb [signed-by=/etc/apt/keyrings/grafana.gpg] https://apt.grafana.com stable main\n' > /etc/apt/sources.list.d/grafana.list

apt-get update -q
apt-get install -y -q --no-install-recommends caddy alloy
if [ -n "${MAXMIND_ACCOUNT_ID:-}" ]; then apt-get install -y -q --no-install-recommends geoipupdate; fi
if [ "${RADA_NOMINATIM_DOCKER:-0}" = 1 ]; then apt-get install -y -q --no-install-recommends docker.io docker-compose-v2; fi
install -d -m 0755 /var/log/caddy

log "ssh hardening (key only, root with key only, port $SSH_PORT)"
rm -f /etc/ssh/sshd_config.d/90-rada.conf
sed "s/__SSH_PORT__/$SSH_PORT/" "$HERE/sshd-rada.conf" > /etc/ssh/sshd_config.d/00-rada.conf
sshd -t || die "sshd config invalid"
SSHD_EFFECTIVE="$(sshd -T)"
for want in "port $SSH_PORT" "passwordauthentication no" "kbdinteractiveauthentication no" \
  "permitrootlogin (without-password|prohibit-password)" "authenticationmethods publickey" "allowtcpforwarding no" \
  "allowagentforwarding no" "allowstreamlocalforwarding no" "x11forwarding no" "permittunnel no"; do
  grep -Eqx "$want" <<<"$SSHD_EFFECTIVE" \
    || die "sshd does not apply '$want'; a file read before 00-rada.conf sets it (check /etc/ssh/sshd_config and sshd_config.d)"
done
systemctl reload ssh 2>/dev/null || systemctl reload sshd

log "journald retention"
install -d /etc/systemd/journald.conf.d
install -m 0644 "$HERE/journald-rada.conf" /etc/systemd/journald.conf.d/rada.conf
systemctl restart systemd-journald

log "unattended upgrades with a nightly reboot window at 23:00 UTC (02:00 Nairobi)"
install -m 0644 "$HERE/unattended-upgrades-rada.conf" /etc/apt/apt.conf.d/52rada-unattended
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades

log "dnsmasq as the only resolver, answering only allowlisted names and filling nftables sets from the answers"
dnsmasq --version | has_word nftset || die "this dnsmasq build has no nftset support"
install -d /etc/systemd/resolved.conf.d
printf '[Resolve]\nDNS=127.0.0.1\nDNSStubListener=no\n' > /etc/systemd/resolved.conf.d/rada.conf
systemctl restart systemd-resolved
rm -f /etc/resolv.conf
printf 'nameserver 127.0.0.1\noptions trust-ad\n' > /etc/resolv.conf
sed -e "s/__DNS1__/$DNS1/g" -e "s/__DNS2__/$DNS2/g" -e "s/__DB_HOST__/$DB_HOST/g" \
    -e "s/__SENTRY_HOST__/${SENTRY_HOST:-sentry.invalid}/g" -e "s/__GRAFANA_HOST__/${GRAFANA_HOST:-grafana.invalid}/g" \
    -e "s/__HC_HOST__/$HC_HOST/g" -e "s/__SPACES_HOST__/${SPACES_HOST:-spaces.invalid}/g" \
    -e "s/__GEOCODER_HOST__/$GEOCODER_HOST/g" -e "s/__SES_HOST__/$SES_HOST/g" \
    "$HERE/dnsmasq-rada.conf.tmpl" > /etc/dnsmasq.d/rada.conf
sed -e "s/__DNS1__/$DNS1/g" -e "s/__DNS2__/$DNS2/g" "$HERE/dnsmasq-rada-deploy.conf" > /etc/rada/dnsmasq-deploy.conf
rm -f /etc/dnsmasq.d/rada-deploy.conf
install -m 0755 "$HERE/rada-egress" /usr/local/sbin/rada-egress
install -d /etc/systemd/system/dnsmasq.service.d
printf '[Unit]\nAfter=nftables.service\nPartOf=nftables.service\n' > /etc/systemd/system/dnsmasq.service.d/rada.conf
systemctl daemon-reload
systemctl enable --quiet dnsmasq
systemctl restart dnsmasq
getent ahostsv4 "$DB_HOST" >/dev/null || log "WARNING: $DB_HOST did not resolve through dnsmasq"

log "nftables egress allowlist (checked now, loaded last under a dead-man switch)"
sed -e "s/__SSH_PORT__/$SSH_PORT/g" -e "s/__DNS1__/$DNS1/g" -e "s/__DNS2__/$DNS2/g" -e "s/__DB_PORT__/$DB_PORT/g" \
    -e "s/__NTP_USER__/$NTP_USER/g" "$HERE/nftables.conf" > /etc/nftables.conf
nft -c -f /etc/nftables.conf || die "nftables rules do not parse"
install -m 0755 "$HERE/rada-firewall" /usr/local/sbin/rada-firewall

log "caddy (admin API on a socket only the caddy user can reach)"
install -d /etc/systemd/system/caddy.service.d
install -m 0644 "$HERE/caddy-rada.conf" /etc/systemd/system/caddy.service.d/rada.conf
systemctl daemon-reload
sed "s/api\.radatrack\.veripay\.ke/$API_HOSTNAME/g" "$HERE/Caddyfile" > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile || die "Caddyfile invalid"
systemctl enable --quiet caddy
systemctl restart caddy

log "grafana alloy"
install -d -m 0755 /etc/alloy
install -m 0644 "$HERE/alloy.config" /etc/alloy/config.alloy
{
  printf 'CONFIG_FILE="/etc/alloy/config.alloy"\n'
  printf 'CUSTOM_ARGS="--server.http.listen-addr=127.0.0.1:12345 --disable-reporting"\n'
  printf 'GRAFANA_REMOTE_WRITE_URL=%s\n' "${GRAFANA_REMOTE_WRITE_URL:-}"
  printf 'GRAFANA_REMOTE_WRITE_USER=%s\n' "${GRAFANA_REMOTE_WRITE_USER:-}"
  printf 'GRAFANA_REMOTE_WRITE_PASSWORD=%s\n' "${GRAFANA_REMOTE_WRITE_PASSWORD:-}"
} > /etc/default/alloy
chmod 0600 /etc/default/alloy
if [ -n "${GRAFANA_REMOTE_WRITE_URL:-}" ]; then
  alloy validate /etc/alloy/config.alloy >/dev/null 2>&1 || log "WARNING: alloy validate reported a problem; check journalctl -u alloy after start"
  systemctl enable --quiet alloy
  systemctl restart alloy
else
  systemctl disable --quiet --now alloy || true
  log "GRAFANA_REMOTE_WRITE_URL unset; alloy installed but disabled"
fi

if [ -n "${MAXMIND_ACCOUNT_ID:-}" ]; then
  log "geoipupdate (GeoLite2-Country weekly)"
  printf 'AccountID %s\nLicenseKey %s\nEditionIDs GeoLite2-Country\nDatabaseDirectory /var/lib/GeoIP\n' \
    "$MAXMIND_ACCOUNT_ID" "${MAXMIND_LICENSE_KEY:?}" > /etc/GeoIP.conf
  chmod 0600 /etc/GeoIP.conf
  install -d -m 0755 /var/lib/GeoIP
  geoipupdate || log "WARNING: first geoipupdate failed; the timer retries"
fi

if [ "${RADA_NOMINATIM_DOCKER:-0}" = 1 ]; then
  log "docker for nominatim (host networking, docker keeps its hands off the firewall)"
  install -d /etc/docker
  printf '{"iptables": false, "ip6tables": false, "log-driver": "journald"}\n' > /etc/docker/daemon.json
  systemctl enable --quiet docker
  systemctl restart docker
fi

log "loading the firewall"
rada-firewall apply

cat <<CHECKLIST

Bootstrap complete. Manual steps that cannot be scripted from inside the droplet:
  0. NOW, within 3 minutes: open a NEW session (over the tailnet if this host runs tailscaled) and run
     rada-firewall confirm. If no new session gets in, wait: the firewall reverts by itself.
  1. DigitalOcean: assign the reserved IP to this droplet and point every tracker profile at it.
  2. DigitalOcean: add the droplet tag "rada-prod" to the managed database's trusted sources (not this IP).
  3. DigitalOcean: DNS A record $API_HOSTNAME -> reserved IP; Caddy fetches the certificate on first request.
  4. Put the current $ENV_FILE and the backup private key into the break-glass kit.
  5. Deploy: deploy/deploy.sh <git-sha>; then deploy/deploy.sh health.
  6. Record the elapsed time of this rebuild in docs/ops/drills.md.
CHECKLIST
