#!/usr/bin/env bash
# Installs Telegarr for real, then checks that a broken update is undone. Changes the system it runs on,
# so only use it on a throwaway machine with systemd, as GitHub's tests do. Run as root.
set -euo pipefail

[ ! -e /opt/telegarr ] || { echo "Telegarr is already installed here. Use a throwaway machine." >&2; exit 1; }
work="$(mktemp -d)"
cp -R "$(dirname "$0")/.." "$work/src"
cd "$work/src"
good="$(cat VERSION)"

check() {                            # which version is installed, and does it run?
  local pid
  [ "$(cat /opt/telegarr/.installed_version)" = "$1" ] || { echo "FAILED: $1 should be installed" >&2; exit 1; }
  pid="$(systemctl show -P MainPID telegarr)"
  if [ "$pid" = 0 ] || ! curl -sf -o /dev/null http://127.0.0.1:8990/; then echo "FAILED: $1 isn't running" >&2; exit 1; fi
  [ ! -e /opt/telegarr/previous ] || { echo "FAILED: the copy is still there" >&2; exit 1; }
  echo "OK: $1 is installed and runs"
}

noted() {                            # the newest update log says this, and belongs to Telegarr alone
  local log
  sleep 1                            # the next one gets another name
  log="$(find /var/lib/telegarr/logs/update -name '*.txt' | sort | tail -n 1)"
  grep -qF "$1" "$log" || { echo "FAILED: the update log doesn't say: $1" >&2; exit 1; }
  [ "$(stat -c '%U %a' "$log")" = "telegarr 600" ] || { echo "FAILED: others can read the update log" >&2; exit 1; }
  echo "OK: the update log says: $1"
}

echo "### First install"
bash install.sh
cd /opt/telegarr
runuser -u telegarr -- venv/bin/python -c '
from telegarr.auth import hash_password
from telegarr.config import CONFIG, write_private
write_private(CONFIG, {"web_password": hash_password("only for this test")})'
systemctl enable --quiet --now telegarr
sleep 5
check "$good"

echo "### An update that works"
cd "$work/src"
echo 90.0.0 > VERSION
bash install.sh
check 90.0.0
noted "|Info|Update|Telegarr $good -> 90.0.0, restarted."

echo "### An update that crashes"
echo 90.0.1 > VERSION
sed -i '1i raise RuntimeError("broken on purpose")' telegarr/__main__.py
if bash install.sh; then echo "FAILED: it should have said that the update failed" >&2; exit 1; fi
check 90.0.0
noted "RuntimeError: broken on purpose"
sed -i 1d telegarr/__main__.py

echo "### An update with a package that isn't the one we checked"
echo 90.0.2 > VERSION
echo "segno==1.6.5 --hash=sha256:$(printf '0%.0s' {1..64})" > requirements.txt
if bash install.sh; then echo "FAILED: the wrong package was accepted" >&2; exit 1; fi
check 90.0.0
noted "DO NOT MATCH THE HASHES"
