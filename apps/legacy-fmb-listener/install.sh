#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

id fmb >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /var/lib/fmb-listener --shell /usr/sbin/nologin fmb

if [ -L /var/lib/fmb-listener ] && [ -d /var/lib/private/fmb-listener ]; then
  systemctl stop fmb-listener
  rm /var/lib/fmb-listener
  mv /var/lib/private/fmb-listener /var/lib/fmb-listener
fi
install -d -m 0750 -o fmb -g fmb /var/lib/fmb-listener
chown -R fmb:fmb /var/lib/fmb-listener

install -d -m 0755 /opt/fmb-listener
install -m 0644 listener.py store.py fmbctl.py commission.py credentials.py profile.txt /opt/fmb-listener/
install -m 0644 fmb-listener.service /etc/systemd/system/fmb-listener.service
cat > /usr/local/bin/fmbctl <<'WRAP'
#!/bin/sh
exec runuser -u fmb -- /usr/bin/python3 /opt/fmb-listener/fmbctl.py --db /var/lib/fmb-listener/fmb.db "$@"
WRAP
chmod 0755 /usr/local/bin/fmbctl
if [ ! -f /etc/fmb-listener.env ]; then
  printf 'FMB_PORT=5027\nFMB_IMEIS=354002395635202\n' > /etc/fmb-listener.env
  chmod 0644 /etc/fmb-listener.env
fi

systemctl daemon-reload
systemctl enable fmb-listener
systemctl restart fmb-listener
sleep 2
systemctl is-active fmb-listener
ss -tlnH 'sport = :5027'
journalctl -u fmb-listener -n 5 --no-pager -o cat
fmbctl devices
