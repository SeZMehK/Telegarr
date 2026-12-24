# Telegarr changelog

Version format: MAJOR.MINOR.PATCH. Every update gets a new number.

## 0.3.0 — 2026-12-24
- Alerts to Discord and Home Assistant, under Settings > Connect: when a video needs attention, when a
  download fails, and, if you want, for every import. Each has a Test button
- Choose the name and avatar that Telegarr posts with in Discord
- Alerts link straight to the right page of the web UI
## 0.2.1 — 2026-12-24
- **Important fix:** picking a movie or episode by hand acted on the files already in the library instead
  of the new download. Replacing a movie failed, and picking an episode could have changed other episodes
  of that show. Telegarr now refuses to import anything outside its own download folder
- Close-spelling matches work again: they failed for the same reason

## 0.2.0 — 2026-12-24
- Web UI on port 8990: activity with live progress, history, settings, health checks and the log.
  It works on phones too. It stays off until you set a password with `telegarr password`
- Needs attention: search your library, pick the right movie or episode, and import it from there
- **Changed:** automatic imports never replace an existing file. Before, Radarr or Sonarr could still
  replace one when they recognised the exact name and saw an upgrade. Those videos now wait under
  Needs attention, where replacing a file takes a clear yes
- Downloads can be cancelled, and failed ones retried
- Changing the watched channel in `telegarr setup` no longer mixes up the two channels' messages
- No more locale warnings during install and update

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
