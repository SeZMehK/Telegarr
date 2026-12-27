# Telegarr changelog

Version format: MAJOR.MINOR.PATCH. Every update gets a new number.

## 0.17.0 — 2026-12-27
Logs work more like Sonarr's:
- **Update logs:** every install and update has its own file, under System > Log files > Updates. If an update was
  undone, the reason is in there
- **Log size limit** under Settings > General, from 1 to 10 MB. The last 50 full files of each kind are kept
- The log level is Debug now, unless you saved another one
- Older files are called `telegarr.0.txt` instead of `telegarr.txt.1`, so every phone and computer opens them. The ones
  you have are renamed
- Events go after 7 days. They used to stay until there were 2,000

## 0.16.1 — 2026-12-27
- **Fixed:** the empty folder of an imported video stayed until another video came in. Now it's removed right after
  the import, and Telegarr also looks for leftovers every 10 minutes. As before, only folders it made itself, and only
  when they're empty

## 0.16.0 — 2026-12-27
- **An update that doesn't work is undone.** `update` checks that the new version keeps running and that the web UI
  comes back. If not, it puts back the version you had. Settings and downloads aren't touched
- Python packages are checked against known fingerprints, so an altered download is refused
- GitHub looks for security problems in those packages every week, and suggests newer versions
- Telegarr can't change the system folders of its container any more

## 0.15.1 — 2026-12-26
- **Shorter hints on the buttons:** one to three words, such as Keep mine, Replace or Check daily. Screen readers still
  get the full wording

## 0.15.0 — 2026-12-26
- **Choose how many videos History keeps:** any number up to 5,000, with the pencil next to All,
  Movies and Episodes. It stays at 500 until you change it, and the totals always count everything
- A long history stays quick: the web UI only fetches it when it has changed, and shows more as you scroll

## 0.14.4 — 2026-12-26
- **Fixed:** the clean-up after an import removed every empty folder inside the download folder, also ones that
  Telegarr didn't make. Now it only removes its own. Files were never affected
- Telegarr doesn't accept a Radarr or Sonarr library folder as its download folder any more
- The web UI uses much less data while it's open, which helps with a long history
- The install guide says how to fix a share that Telegarr can't write to, and how to remove Telegarr

## 0.14.3 — 2026-12-26
- **Installing on Proxmox:** choose the container's cores, memory, disk size and a fixed IP address with `CORES`,
  `MEMORY`, `DISK`, `IP` and `GATEWAY`. The README lists every option. Nothing changes for existing containers

## 0.14.2 — 2026-12-26
- **The themes have new names:** Reactor is the dark one, and Wellspring the light one. If you had picked one
  before, choose it once more under Settings > General

## 0.14.1 — 2026-12-26
- **Easier first sign-in:** Settings > Telegram shows step by step how to get your `api_id` and `api_hash`, with a
  link to the right page and what to do when Telegram's form only says ERROR

## 0.14.0 — 2026-12-26
- **Username:** the web UI asks for a username and a password. **After this update your username is `admin`.**
  Run `telegarr password` to choose another one. You can keep your password by pressing Enter
- **Proxmox console:** it opens signed in, unless you gave the container's root account a password. It shows
  Telegarr's version, address and commands. `telegarr about` shows the same

## 0.13.0 — 2026-12-26
- **Two themes:** Reactor is the dark look you know, and Wellspring is a new light one. Choose under
  Settings > General
- **Auto** is the default: Telegarr follows the light or dark setting of your phone or computer. Each device
  keeps its own choice

## 0.12.0 — 2026-12-26
- **A new look**, for phones and computers. Posters bring the color, and each Radarr and Sonarr has a lit
  name tag, so you see at a glance where a video goes
- **Buttons are icons.** Point at one to see what it does, or hold it on a phone. Holding never presses it
- **Menus:** on a computer, Settings and System open a list in the side menu, which stays in view while the
  page scrolls. On a phone, the tabs are at the bottom, and each part of Settings and System has its own page
- **Settings** has separate pages for Downloads and Titles (presets and remembered names)
- **Offline apps** show in the side menu, or at the top on a phone. Telegarr checks once a minute, only while
  the page is open
- **History** is grouped by day. Tap a row to see the original file name
- **Cancelled and dismissed videos** are in History too. They don't count in the totals
- **Download again** from History (on a phone, tap the row first). It goes through the same check as a new video, so a file you already have
  is never replaced without asking you. The video must still be in your Telegram channel
- **Adding a title** with a preset shows its folder, quality and tags first
- Clearer messages when an app can't be reached

## 0.11.1 — 2026-12-25
- Discord alerts show the Telegarr logo beside its name by themselves, like Radarr's and Sonarr's. The "Use
  the Telegarr logo" button is gone

## 0.11.0 — 2026-12-25
- **Downloads go on where they stopped** after a lost connection, a long pause or a restart, instead of
  starting from zero
- **Presets:** keep a folder, quality profile and tags under one name, and add titles with one tap
- **Unlisted episodes:** when Sonarr doesn't list an episode yet, Telegarr looks again every 6 hours and
  imports it once it's there
- **Recycling Bin:** the warning before you replace a file says whether you can get the old one back, and
  System shows which of your apps have no Recycling Bin
- **Dismiss** can delete the downloaded file too
- **History** has a search box and totals
- **Backup and restore** of your settings, presets, remembered names and history, under Settings > General

## 0.10.2 — 2026-12-24
- Discord alerts can show Telegarr's logo beside its name, like Radarr's and Sonarr's. Press "Use the
  Telegarr logo" under Settings > Connect

## 0.10.1 — 2026-12-24
- Fixed: phones showed "Sent an image" for a Discord alert with a poster. They show the reason again, and
  which video it is about

## 0.10.0 — 2026-12-24
- **Posters in Discord alerts**, when Telegarr knows which title it is
- **Logs like Radarr's and Sonarr's:** System > Events with levels, and System > Log files to download.
  They stay after a restart. Choose Info, Debug or Trace under Settings > General
- Keys, passwords and webhook addresses never end up in a log
- Signing out moved to Settings > General

## 0.9.0 — 2026-12-24
- **Posters** on Activity, History, Needs attention and in the search results. They come from your own
  Radarr and Sonarr, or for new titles from TMDB and TheTVDB. Your browser only asks Telegarr for them

## 0.8.0 — 2026-12-24
- **Tags** when you add a movie or show: tap the ones Radarr or Sonarr already has, or type a new one

## 0.7.2 — 2026-12-24
- When you add a title, each folder shows its own name first, with the full path below it. Long paths ran
  off the side on phones

## 0.7.1 — 2026-12-24
- A show whose TheTVDB entry still waits for approval can be found by name but not added. Telegarr now
  says so, and "Keep checking" waits until the show can really be added

## 0.7.0 — 2026-12-24
- **Whole seasons at once:** episodes of one show that need the same answer share a card, and one alert.
  Add or choose the show once, and every episode finds its own place
- **Remembered names:** when you pick the show for a name Telegarr didn't recognise, later episodes with
  that name go there too. See and forget them under Settings > Apps
- **Keep checking:** for titles that are too new to be listed. Telegarr searches once a day and alerts you
  when you can add it. It never adds anything by itself
- **Queue controls:** pause and resume, also in the middle of a download, and move a video to the top
- Download hours, under Settings > Apps: only start downloads at night, for example. "Now" makes an exception

## 0.6.1 — 2026-12-24
- Fixed: long lists of titles or episodes overlapped and couldn't be read, most of all on phones
- Descriptions are cut to two lines, and picking a new title brings its folder choices into view

## 0.6.0 — 2026-12-24
- **Checks before downloading:** Telegarr looks in your library first. If you already have the video, it
  asks before downloading and shows both copies side by side
- **Add missing titles** from Needs attention: pick the title, folder and quality profile, and the video
  downloads and imports by itself. Telegarr never makes Radarr or Sonarr search
- **Several Radarrs and Sonarrs**, under Settings > Apps. A video goes to the one that has the title, and
  Telegarr asks when more than one does. Your current settings carry over
- Anime names like `[Group] Show - 05` work for shows that Sonarr has as anime
- Episodes go to the show with exactly that name first. Before, Sonarr could pick another show that has
  the name as a nickname
- An import that worked but whose answer got lost is no longer reported as a problem
- "Check for updates" says why it can't tell, as with a private repository

## 0.5.0 — 2026-12-24
- The download panel shows the speed, how much is in, and about how long is left. It also says so when
  no data is coming in

## 0.4.0 — 2026-12-24
- Telegram in the web UI, under Settings > Telegram: enter your API info, sign in by scanning a QR code,
  and pick a private channel or have Telegarr make one
- Switch to another channel or account there too. The current one keeps working until the new one is ready
- A new install only needs `telegarr password` in the terminal. The rest can be done in the browser
- `telegarr signin` takes your Two-Step Verification password in the terminal when an account has one
- If Telegram signs Telegarr out, the web UI stays up and says so
- Renaming the watched channel in Telegram no longer breaks anything
- Telegarr shows up under its own name in Telegram's list of devices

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
