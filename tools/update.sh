#!/usr/bin/env bash
# Telegarr updater
#   update            install the latest version from GitHub
#   update v0.1.0     install a specific version (also for rolling back)
#   update --check    only show installed and latest version
set -euo pipefail
export LC_ALL=C.UTF-8

main() {
  local src=/opt/telegarr/src want="${1:-main}" repo installed latest ref target
  [ "$(id -u)" = 0 ] || { echo "Run this as root." >&2; exit 1; }
  repo="$(cat /etc/telegarr/repo 2>/dev/null || echo https://github.com/SeZMehK/Telegarr.git)"
  [ -d "$src/.git" ] || git clone -q "$repo" "$src"
  git -C "$src" remote set-url origin "$repo"
  git -C "$src" fetch -q --tags --force origin

  installed="$(cat /opt/telegarr/.installed_version 2>/dev/null || echo none)"
  latest="$(git -C "$src" show origin/main:VERSION | tr -d '[:space:]')"
  if [ "$want" = --check ]; then
    echo "installed: $installed   latest: $latest"
    exit 0
  fi
  if [ "$want" = main ]; then
    ref=origin/main
    if [ "$latest" = "$installed" ]; then
      echo "Telegarr is up to date ($installed)."
      exit 0
    fi
  else
    ref="refs/tags/v${want#v}"
    git -C "$src" rev-parse -q --verify "$ref" >/dev/null || {
      echo "No version $want. Available:" >&2
      git -C "$src" tag -l 'v*' --sort=-v:refname >&2
      exit 1
    }
  fi
  target="$(git -C "$src" show "$ref:VERSION" | tr -d '[:space:]')"
  echo "Telegarr $installed -> $target"
  git -C "$src" checkout -q --force --detach "$ref"
  bash "$src/install.sh"
}

main "$@"
