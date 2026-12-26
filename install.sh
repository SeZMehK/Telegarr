#!/usr/bin/env bash
# Install or update Telegarr on Debian 12/13. Run as root from the repository folder.
#   SHARE_GID=1234   optional: numeric group that owns your media share; the service joins it
set -euo pipefail
export LC_ALL=C.UTF-8

APP=/opt/telegarr
DATA=/var/lib/telegarr
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SHARE_GID="${SHARE_GID:-}"

[ "$(id -u)" = 0 ] || { echo "Run this as root." >&2; exit 1; }
[[ "$SHARE_GID" =~ ^[0-9]*$ ]] || { echo "SHARE_GID must be a number." >&2; exit 1; }
OLD="$(cat "$APP/.installed_version" 2>/dev/null || echo none)"
NEW="$(tr -d '[:space:]' < "$SRC/VERSION")"

echo "==> Installing packages"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv ca-certificates git >/dev/null

echo "==> Service user"
id telegarr >/dev/null 2>&1 || useradd --system --user-group --home-dir "$DATA" --shell /usr/sbin/nologin telegarr
if [ -n "$SHARE_GID" ]; then
  getent group "$SHARE_GID" >/dev/null || groupadd -g "$SHARE_GID" media-share
  usermod -aG "$(getent group "$SHARE_GID" | cut -d: -f1)" telegarr
fi
install -d -m 700 -o telegarr -g telegarr "$DATA"
install -d -m 755 "$APP"

echo "==> Python packages"
[ -x "$APP/venv/bin/pip" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --disable-pip-version-check -r "$SRC/requirements.txt"

echo "==> Telegarr $NEW"
rm -rf "$APP/telegarr"
cp -R "$SRC/telegarr" "$APP/telegarr"
cp "$SRC/VERSION" "$APP/VERSION"
install -m 644 "$SRC/tools/telegarr.service" /etc/systemd/system/telegarr.service
install -m 755 "$SRC/tools/telegarr" /usr/bin/telegarr
# Short 'update' command, unless something else already uses that name
if [ ! -e /usr/bin/update ] || [ "$(readlink /usr/bin/update)" = /usr/bin/telegarr-update ]; then
  ln -sfn /usr/bin/telegarr-update /usr/bin/update
fi
# Replace the updater in one step: it may be the script that is running us
install -m 755 "$SRC/tools/update.sh" /usr/bin/.telegarr-update.new
mv -f /usr/bin/.telegarr-update.new /usr/bin/telegarr-update
systemctl daemon-reload
bash "$SRC/tools/console.sh" || echo "Couldn't set up the Proxmox console. Telegarr itself is fine." >&2
echo "$NEW" > "$APP/.installed_version"

if systemctl is-enabled --quiet telegarr 2>/dev/null; then
  systemctl restart telegarr
  echo "Telegarr $OLD -> $NEW, restarted."
else
  echo "Telegarr $NEW installed. Next, choose one:"
  echo "  telegarr password   set a username and password, then do the rest in the web UI"
  echo "  telegarr setup      do everything here in the terminal"
fi
