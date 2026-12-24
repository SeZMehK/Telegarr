# Telegarr changelog

Version format: MAJOR.MINOR.PATCH. Every update gets a new number.

## 0.1.1 — 2026-12-24
- Proxmox script: use the Debian template that matches the host's processor. It could pick the ARM
  one on an Intel or AMD host, and the container then failed to start

## 0.1.0 — 2026-12-24
- First version: watches one private Telegram channel you own, downloads the videos you forward
  there, and imports them into Radarr (movies) or Sonarr (episodes)
- One status message per video in the channel, from Queued to Imported or Needs attention
- Close-spelling match for titles that Radarr or Sonarr don't recognise, never replacing a file
- Waits when the storage isn't mounted, and catches up on videos forwarded while it was off
- `telegarr setup`, `status`, `logs` and `update`, plus a Proxmox container script
