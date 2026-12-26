#!/usr/bin/env bash
# Makes the Proxmox console of this container useful: signed in, with Telegarr's address in view.
# Called by install.sh. Does nothing outside an LXC container.
set -euo pipefail

[ "$(systemd-detect-virt --container 2>/dev/null || true)" = lxc ] || exit 0

# Shown when a shell opens
cat > /etc/profile.d/telegarr.sh <<'EOF'
case $- in *i*) [ "$(id -u)" != 0 ] || telegarr about || true ;; esac
EOF
# Debian's standard text about its license, unless somebody wrote their own
if grep -q "programs included with the Debian GNU/Linux system" /etc/motd 2>/dev/null; then : > /etc/motd; fi

# Without a password for root, nobody could get past the console's login, only in with 'pct enter'.
# With a password, the login stays as it is.
state="$(passwd -S root | cut -d' ' -f2)"
dir=/etc/systemd/system/container-getty@1.service.d
if [ "$state" != P ] && ! ls "$dir"/*.conf >/dev/null 2>&1; then
  install -d -m 755 "$dir"
  cat > "$dir/telegarr.conf" <<'EOF'
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin root --noclear --keep-baud tty%I 115200,38400,9600 $TERM
EOF
  systemctl daemon-reload
  systemctl try-restart container-getty@1.service || true
  echo "The Proxmox console of this container opens without a login now."
fi
