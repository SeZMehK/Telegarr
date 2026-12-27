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

# Everything below is also written to a file, for System > Log files > Updates in the web UI.
# The real work runs in a second copy of this script, so the first can still save that file when it's stopped.
keep_log() {
  local line
  trap '' INT TERM HUP PIPE
  while IFS= read -r line; do
    printf '%s\n' "$line" 2>/dev/null || true
    printf '%(%Y-%m-%d %H:%M:%S)T.0|Info|Update|%s\n' -1 "$line" >> "$1"
  done
}
if [ "${1:-}" != --logged ]; then
  notes="$(mktemp)"
  printf '%(%Y-%m-%d %H:%M:%S)T.0|Info|Update|%s\n' -1 "Installing Telegarr $NEW. Installed before: $OLD" > "$notes"
  trap : INT TERM HUP PIPE
  code=0
  bash "$SRC/install.sh" --logged 2>&1 | keep_log "$notes" || code=${PIPESTATUS[0]}
  if id telegarr >/dev/null 2>&1; then               # as Telegarr itself, because it's the owner of that folder
    # shellcheck disable=SC2016
    runuser -u telegarr -- sh -c 'umask 077; mkdir -p "$1" && cat > "$1/$2" && ls "$1" | sort -r | tail -n +21 | while read -r f; do rm -f "$1/$f"; done' \
      _ "$DATA/logs/update" "$(date +%Y.%m.%d-%H.%M.%S).txt" < "$notes" || true
  fi
  rm -f "$notes"
  exit "$code"
fi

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

# An update that doesn't work is undone: keep the version that runs now until the new one has shown that it does
PREV="$APP/previous"
FILES=(venv telegarr VERSION .installed_version)
SYSTEM=(/etc/systemd/system/telegarr.service /usr/bin/telegarr /usr/bin/telegarr-update)

web_answers() {                                      # is the web UI on, and does it answer?
  "$APP/venv/bin/python" -I - "$DATA/config.json" 2>/dev/null <<'PY'
import json, sys, urllib.error, urllib.request
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
try:
    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{cfg.get('web_port', 8990)}/", timeout=5)
except urllib.error.HTTPError:
    pass
PY
}

works() {                                            # it kept running for 15 seconds, and the web UI answers again
  local pid now steady=0
  pid="$(systemctl show -P MainPID telegarr)"
  for _ in $(seq 90); do
    sleep 1
    now="$(systemctl show -P MainPID telegarr)"
    [ "$now" != 0 ] && [ "$now" = "$pid" ] && systemctl is-active --quiet telegarr || return 1
    steady=$((steady + 1))
    if [ "$steady" -ge 15 ] && { [ -z "$HAD_WEB" ] || web_answers; }; then return 0; fi
  done
  return 1
}

undo() {
  local code=$?
  trap - EXIT
  trap '' INT TERM HUP                               # don't stop halfway
  set +e
  [ "$code" != 0 ] || code=1
  echo "==> Telegarr $NEW couldn't be installed, or doesn't run here. Going back to $OLD" >&2
  if [ -n "$STARTED" ]; then
    echo "The last thing it said:" >&2
    journalctl -u telegarr --since "$STARTED" -n 25 --no-pager -o cat | sed 's/^/    /' >&2
  fi
  systemctl stop telegarr
  local f
  for f in "${FILES[@]}"; do rm -rf "${APP:?}/$f"; mv "$PREV/$f" "$APP/$f"; done
  for f in "${SYSTEM[@]}"; do
    if [ -e "$PREV/system/${f##*/}" ]; then cp -p "$PREV/system/${f##*/}" "$f.old" && mv -f "$f.old" "$f"; fi
  done
  systemctl daemon-reload
  systemctl start telegarr
  if works; then
    rm -rf "$PREV"
    echo "Telegarr $OLD is running again. Your settings and downloads weren't touched." >&2
  else
    echo "Telegarr $OLD is back, but isn't running well either, so the cause may be something else." >&2
  fi
  echo "You can read this again in the web UI, under System > Log files > Updates." >&2
  exit "$code"
}

HAD_WEB=""
SAFE=""
STARTED=""
if [ -d "$APP/venv" ] && [ -f "$APP/.installed_version" ] && systemctl is-active --quiet telegarr; then
  if web_answers; then HAD_WEB=1; fi
  rm -rf "$PREV"
  install -d -m 700 "$PREV" "$PREV/system"
  for f in "${FILES[@]}"; do cp -a "$APP/$f" "$PREV/$f"; done
  for f in "${SYSTEM[@]}"; do [ ! -f "$f" ] || cp -p "$f" "$PREV/system/"; done
  SAFE=1
  trap undo EXIT
  trap 'exit 130' INT TERM HUP
fi

echo "==> Python packages"
[ -x "$APP/venv/bin/pip" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --disable-pip-version-check --require-hashes -r "$SRC/requirements.txt"

echo "==> Telegarr $NEW"
rm -rf "$APP/telegarr"
cp -R "$SRC/telegarr" "$APP/telegarr"
cp "$SRC/VERSION" "$APP/VERSION"
install -m 644 "$SRC/tools/telegarr.service" /etc/systemd/system/telegarr.service
# Some containers don't allow the read-only system folders. Telegarr runs without them there
if ! systemd-run --quiet --wait -p ProtectSystem=full -p PrivateTmp=true true 2>/dev/null; then
  sed -i '/^ProtectSystem=/d; /^PrivateTmp=/d' /etc/systemd/system/telegarr.service
fi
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
  STARTED="$(date '+%Y-%m-%d %H:%M:%S')"
  systemctl restart telegarr
  if [ -n "$SAFE" ]; then
    echo "==> Checking that $NEW works (up to 90 seconds)"
    works || exit 1                                  # undo takes over
    trap - EXIT INT TERM HUP
    rm -rf "$PREV"
  fi
  echo "Telegarr $OLD -> $NEW, restarted."
else
  trap - EXIT INT TERM HUP
  rm -rf "$PREV"
  echo "Telegarr $NEW installed. Next, choose one:"
  echo "  telegarr password   set a username and password, then do the rest in the web UI"
  echo "  telegarr setup      do everything here in the terminal"
fi
