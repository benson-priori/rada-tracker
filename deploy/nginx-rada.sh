#!/usr/bin/env bash
# Put Rada's sites on the droplet's existing nginx, which also serves an unrelated application (the user's
# decision, 2026-10-30). Only Rada's files under conf.d change; every change is checked with `nginx -t` before a
# reload, and a refused file is put back as it was, so the other application never sees a broken config.
#
#   nginx-rada.sh install [api|web]   port 80 site, then that group's certificate (certbot webroot, once), then its
#                                     HTTPS site file. api, the default, is api.radatrack alone: the web apps run
#                                     on MochaHost. web adds radatrack and office, for when they move here.
#   nginx-rada.sh remove              take all of Rada's sites out again and reload; the certificates are kept
#
# Needs nginx and certbot (apt-get install -y certbot). The group's DNS A records must point at this droplet before
# `install`, or the certificate request fails and nothing past port 80 is installed.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
CONF_DIR="${RADA_NGINX_CONF_DIR:-/etc/nginx/conf.d}"
ACME_ROOT="${RADA_ACME_ROOT:-/var/www/rada-acme}"
API_DOMAINS=(api.radatrack.veripay.ke)
WEB_DOMAINS=(radatrack.veripay.ke office.radatrack.veripay.ke)
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*"; exit 1; }

apply() {
  local name
  for name in "$@"; do
    if [ -f "$CONF_DIR/$name" ]; then cp -p "$CONF_DIR/$name" "$WORK/$name"; fi
    install -m 0644 "$HERE/nginx/$name" "$CONF_DIR/$name"
  done
  if ! nginx -t -q; then
    for name in "$@"; do
      if [ -f "$WORK/$name" ]; then cp -p "$WORK/$name" "$CONF_DIR/$name"; else rm -f "$CONF_DIR/$name"; fi
    done
    die "nginx -t refused $*; the previous files are back and nginx was not reloaded"
  fi
  systemctl reload nginx
  log "installed $* and reloaded nginx"
}

do_install() {
  local group="${1:-api}" domains=()
  case "$group" in
    api) domains=("${API_DOMAINS[@]}") ;;
    web) domains=("${WEB_DOMAINS[@]}") ;;
    *) die "install takes api (the default) or web, not '$group'" ;;
  esac
  command -v nginx >/dev/null || die "nginx is not installed"
  command -v certbot >/dev/null || die "certbot is not installed: apt-get install -y certbot"
  install -d -m 0755 "$ACME_ROOT"
  apply rada-00-log.conf rada-http.conf
  local cert="${domains[0]}"
  if [ ! -f "/etc/letsencrypt/live/$cert/fullchain.pem" ]; then
    local args=() domain
    for domain in "${domains[@]}"; do args+=(-d "$domain"); done
    log "requesting the certificate for ${domains[*]}"
    certbot certonly --webroot -w "$ACME_ROOT" --cert-name "$cert" "${args[@]}" \
      --non-interactive --agree-tos -m ops@priori.co.ke --deploy-hook "systemctl reload nginx"
  fi
  apply "rada-$group.conf"
}

do_remove() {
  rm -f "$CONF_DIR/rada-api.conf" "$CONF_DIR/rada-web.conf" "$CONF_DIR/rada-http.conf" "$CONF_DIR/rada-00-log.conf"
  nginx -t -q || die "nginx -t fails without Rada's files; the cause is elsewhere in the nginx config"
  systemctl reload nginx
  log "removed Rada's sites and reloaded nginx"
}

[ "$(id -u)" = 0 ] || die "run as root"
case "${1:-}" in
  install) do_install "${2:-api}" ;;
  remove) do_remove ;;
  *) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
