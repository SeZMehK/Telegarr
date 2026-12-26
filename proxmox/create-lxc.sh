#!/usr/bin/env bash
# Create a small Debian 13 container on a Proxmox VE host and install Telegarr in it.
# Run as root in the Proxmox host shell. It doesn't change any other guest.
#
# Required:
#   MOUNT_HOST=/path   media share as mounted on the Proxmox host
#   MOUNT_CT=/path     where the container sees it. Using the same path as your Radarr and
#                      Sonarr containers is easiest.
# Optional (default):
#   CTID (next free)  CT_NAME (telegarr)  STORAGE (local-lvm)  TEMPLATE_STORAGE (local)
#   BRIDGE (vmbr0)    SHARE_GID (none): group ID, inside the container, that can write to the share
#   CORES (1)         MEMORY (512): MB of RAM        DISK (8): GB
#   IP (dhcp): or a fixed address with its prefix, such as 192.0.2.10/24. Needs GATEWAY too
#   REPO (SeZMehK/Telegarr)
set -euo pipefail

CT_NAME="${CT_NAME:-telegarr}"
STORAGE="${STORAGE:-local-lvm}"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-local}"
BRIDGE="${BRIDGE:-vmbr0}"
SHARE_GID="${SHARE_GID:-}"
CORES="${CORES:-1}"
MEMORY="${MEMORY:-512}"
DISK="${DISK:-8}"
IP="${IP:-dhcp}"
GATEWAY="${GATEWAY:-}"
REPO="${REPO:-SeZMehK/Telegarr}"
MOUNT_HOST="${MOUNT_HOST:-}"
MOUNT_CT="${MOUNT_CT:-}"
# GitHub's published ed25519 host key fingerprint
GITHUB_FP="SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU"

die() { echo "STOPPED: $*" >&2; exit 1; }
in_ct() { pct exec "$CTID" -- env LC_ALL=C.UTF-8 "$@"; }

[ "$(id -u)" = 0 ] || die "run this as root"
command -v pct >/dev/null || die "pct not found. Run this on the Proxmox host, not in a container"
[[ -n "$MOUNT_HOST" && -n "$MOUNT_CT" ]] || die "set MOUNT_HOST and MOUNT_CT (see the top of this script)"
[[ -d "$MOUNT_HOST" && -n "$(ls -A "$MOUNT_HOST")" ]] || die "$MOUNT_HOST is missing or empty. Is the share mounted?"
[[ "$CORES" =~ ^[1-9][0-9]*$ ]] || die "CORES must be a whole number, such as 2"
[[ "$MEMORY" =~ ^[1-9][0-9]*$ && "$MEMORY" -ge 256 ]] || die "MEMORY is in MB, without a unit, and at least 256. For 1 GB, use 1024"
[[ "$DISK" =~ ^[1-9][0-9]*$ && "$DISK" -ge 4 ]] || die "DISK is in GB, without a unit, and at least 4"
NET="name=eth0,bridge=$BRIDGE,ip=$IP"
if [ "$IP" = dhcp ]; then
  [ -z "$GATEWAY" ] || die "GATEWAY only works with a fixed IP. Set IP too, such as IP=192.0.2.10/24"
else
  v4='([0-9]{1,3}\.){3}[0-9]{1,3}'
  [[ "$IP" =~ ^$v4/([1-9]|[12][0-9]|3[0-2])$ ]] || die "IP must be dhcp, or an address with its prefix, such as 192.0.2.10/24"
  [[ "$GATEWAY" =~ ^$v4$ ]] || die "a fixed IP needs GATEWAY, usually your router's address, such as 192.0.2.1"
  NET="$NET,gw=$GATEWAY"
fi
CTID="${CTID:-$(pvesh get /cluster/nextid | tr -d '"')}"

if pct config "$CTID" >/dev/null 2>&1; then
  # Picking up an earlier run that stopped halfway
  pct config "$CTID" | grep -x "hostname: $CT_NAME" >/dev/null || die "ID $CTID is already in use"
  [ "$(pct status "$CTID")" = "status: running" ] || pct start "$CTID"
  echo "==> Container $CTID ($CT_NAME) exists, continuing. Its size and network stay as they are"
else
  if qm config "$CTID" >/dev/null 2>&1; then die "ID $CTID is already used by a VM"; fi
  pvesm status --storage "$STORAGE" >/dev/null 2>&1 || die "storage $STORAGE not found"
  [ -d "/sys/class/net/$BRIDGE" ] || die "network bridge $BRIDGE not found"
  echo "==> Debian 13 template"
  pveam update >/dev/null || true
  # Proxmox lists templates for more than one processor type: take the one for this host
  ARCH="$(dpkg --print-architecture)"
  TEMPLATE="$(pveam available --section system | awk '{print $2}' | grep -E "^debian-13-standard_.*_$ARCH\." | sort -V | tail -n1 || true)"
  [ -n "$TEMPLATE" ] || die "no Debian 13 template found for $ARCH"
  pveam list "$TEMPLATE_STORAGE" | grep -F "$TEMPLATE" >/dev/null || pveam download "$TEMPLATE_STORAGE" "$TEMPLATE"
  echo "==> Creating container $CTID ($CT_NAME)"
  pct create "$CTID" "$TEMPLATE_STORAGE:vztmpl/$TEMPLATE" --hostname "$CT_NAME" --ostype debian \
    --unprivileged 1 --features nesting=1 --cores "$CORES" --memory "$MEMORY" --swap 512 \
    --rootfs "$STORAGE:$DISK" --net0 "$NET" --timezone host \
    --onboot 1 --mp0 "$MOUNT_HOST,mp=$MOUNT_CT"
  pct start "$CTID"
fi

echo "==> Waiting for the network"
ok=""
for _ in $(seq 60); do
  if in_ct getent hosts github.com >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[ -n "$ok" ] || die "the container has no internet"
in_ct env DEBIAN_FRONTEND=noninteractive sh -c 'apt-get update -qq && apt-get install -y -qq git openssh-client ca-certificates >/dev/null'

echo "==> Getting Telegarr"
URL="https://github.com/$REPO.git"
if ! in_ct env GIT_TERMINAL_PROMPT=0 git ls-remote "$URL" </dev/null >/dev/null 2>&1; then
  # Private repository: use a read-only key that works for this one repository
  # shellcheck disable=SC2016  # expands inside the container
  in_ct bash -euc '
    install -d -m 700 /root/.ssh
    [ -f /root/.ssh/telegarr_deploy ] || ssh-keygen -q -t ed25519 -N "" -C "telegarr-update" -f /root/.ssh/telegarr_deploy
    keys="$(ssh-keyscan -t ed25519 github.com 2>/dev/null)"
    fp="$(ssh-keygen -lf - <<<"$keys" | cut -d" " -f2)"
    [ "$fp" = "$1" ] || { echo "Unexpected github.com key: $fp" >&2; exit 1; }
    grep -qxF "$keys" /root/.ssh/known_hosts 2>/dev/null || echo "$keys" >> /root/.ssh/known_hosts
    grep -q "^Host github-telegarr$" /root/.ssh/config 2>/dev/null || printf "%s\n" "Host github-telegarr" \
      "  HostName github.com" "  User git" "  IdentityFile /root/.ssh/telegarr_deploy" "  IdentitiesOnly yes" >> /root/.ssh/config
    chmod 600 /root/.ssh/config
  ' _ "$GITHUB_FP" || die "couldn't prepare the GitHub key"
  URL="git@github-telegarr:$REPO.git"
  if ! in_ct git ls-remote "$URL" </dev/null >/dev/null 2>&1; then
    echo
    echo "The repository is private. Add this read-only key at:"
    echo "  https://github.com/$REPO/settings/keys/new"
    echo "Title: telegarr container.  Leave 'Allow write access' OFF."
    echo
    in_ct cat /root/.ssh/telegarr_deploy.pub
    echo
    until in_ct git ls-remote "$URL" </dev/null >/dev/null 2>&1; do
      read -r -p "Press Enter once the key is added (Ctrl+C to stop): " || die "no key added. Run this again to continue"
    done
  fi
fi
# shellcheck disable=SC2016  # expands inside the container
in_ct sh -euc 'mkdir -p /etc/telegarr /opt/telegarr; echo "$1" > /etc/telegarr/repo; [ -d /opt/telegarr/src/.git ] || git clone -q "$1" /opt/telegarr/src' _ "$URL"
in_ct env SHARE_GID="$SHARE_GID" bash /opt/telegarr/src/install.sh

echo
echo "Container $CTID is ready. Finish with:"
echo "  pct exec $CTID -- telegarr password    then do the rest in the web UI, or"
echo "  pct exec $CTID -- telegarr setup       to do everything in the terminal"
