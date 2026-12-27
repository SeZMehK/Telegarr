# Using Telegarr

- [The web UI](#the-web-ui)
- [What you see in the channel](#what-you-see-in-the-channel)
- [How it matches](#how-it-matches)
- [Commands](#commands)
- [Good to know](#good-to-know)

## The web UI

| Page | What's there |
|---|---|
| **Activity** | What's downloading, and the queue. Pause, cancel, or move a video to the top |
| **Attention** | Videos that need a decision from you |
| **History** | What you imported, cancelled or dismissed, with a search box and totals. Download any of it again: on a phone, tap the row first. The pencil sets how many videos to keep, up to 5,000 |
| **Settings** | Apps, Downloads (free space and hours), Titles (presets and remembered names), Telegram, Connect (alerts), General (theme, log level and backup) |
| **System** | Whether everything is connected, events, and log files to download |

Buttons are icons. Point at one to see what it does, or hold it on a phone: that never presses it. On
**Attention** you mostly use these:

| Button | What it does |
|---|---|
| Check | Keeps the file you have |
| Two red arrows | Replaces your file, after asking |
| Plus | Adds the title to Radarr or Sonarr |
| Books, or magnifier | Lets you choose the title yourself |
| Clock | Keeps checking once a day until the title can be added |
| Round arrow | Tries again |
| X | Takes the video off the list |

## What you see in the channel

Each video gets one reply that updates as it goes:

| Message | Meaning |
|---|---|
| `Queued` | Telegarr has it. Videos download one at a time. |
| `Downloading 40% of 2.10 GB` | Updated about once a minute. |
| `Paused at 40%` | You paused downloads in the web UI. |
| `Waiting for the storage` | Your share isn't mounted. It continues when the share is back. |
| `Imported: Title (2024)` | Radarr or Sonarr moved it into your library. |
| `Needs attention` | It needs a decision from you, and says why. |

## How it matches

Telegarr checks your libraries **before** it downloads anything:

1. A file name with an episode number or air date is for Sonarr. Everything else is for Radarr.
   Anime names like `[Group] Show - 05` work too, for shows that Sonarr has as anime.
2. If the name matches a title exactly, that's the one.
3. If not, Telegarr looks for one clear close-spelling match in your library (85% alike, and the same
   year for movies).
4. If you have several Radarrs or Sonarrs, it goes to the one that has the title.

Then it downloads and imports. These wait under **Needs attention** in the web UI instead:

- **You already have it.** You see both copies side by side, and can replace yours or keep it.
- **It isn't in your library.** Add it right there: pick the title, folder, quality profile and tags. Keep
  those choices as a preset, and the next one takes one tap. Telegarr never makes Radarr or Sonarr
  search for it.
- **Two of your apps have it.** Choose where it goes.
- **It isn't clear what it is.** Pick the right title yourself.

Episodes of one show that need the same answer share a card, so you only answer once. When you pick the
show for a name Telegarr didn't recognise, it remembers that for later episodes. You can make it forget
under **Settings > Titles**.

If a title is too new to be listed anywhere, press the clock. Telegarr searches for it once a day
and alerts you when you can add it. It never adds anything by itself.

If the show is in Sonarr but the episode isn't listed yet, Telegarr looks again every 6 hours, and
downloads and imports it once it's there.

**Automatic imports never replace a file you already have**, not even with a better one. Only you can
do that, in the web UI, after a warning that also says whether you can get the old file back.

The X takes a video off the list. If it was already downloaded, Telegarr asks whether to delete the
file too.

If your only Radarr or Sonarr doesn't answer, the video is downloaded first and matched afterwards.

Videos without a file name use the first line of their caption.

## Commands

| Command | What it does |
|---|---|
| `telegarr setup` | Change settings or sign in again, without the web UI |
| `telegarr about` | Version, and the address and username of the web UI |
| `telegarr password` | Turn on the web UI, or change its username or password |
| `telegarr signin` | Enter your Two-Step Verification password during a QR sign-in |
| `telegarr status` | Version, state and the last log lines |
| `telegarr logs` | Follow the log |
| `update` or `telegarr update` | Install the latest version |
| `update --check` | Show the installed and latest version |
| `update v0.1.0` | Install a specific version, or roll back |

The web UI has the same under **System > Events**, and log files to download under **System > Log files**.
Each install or update has its own file there too, under **Updates**.

As in Sonarr, the log level is Debug unless you change it under **Settings > General**. A file that reaches the size
limit (1 MB, or up to 10) gets a number, the last 50 of each kind are kept, and events go after 7 days. Keys, passwords
and webhook addresses are left out, but file names, folders and local addresses aren't, so look before you share one.

## Good to know

- **Folders:** give Telegarr its own folders, such as `Telegarr/Movies` and `Telegarr/TV`, not your
  library folders. Setup leaves a small `.telegarr-storage` file in each. That's how Telegarr knows
  the share is really mounted, so don't delete it.
- **Several Radarrs or Sonarrs:** add them under **Settings > Apps**, and give each one its own download
  folder. `telegarr setup` in the terminal only handles the first of each.
- **Different paths:** if Radarr or Sonarr sees the same folder at another path, setup asks for it.
- **Protected channels:** Telegram doesn't allow forwarding from channels that restrict saving.
- **Backup:** under **Settings > General**. The file holds the keys of your apps and your webhook addresses,
  so keep it private. Your Telegram sign-in and password aren't in it.
- **Recycling Bin:** set one in Radarr and Sonarr (**Settings > Media Management**, with Show Advanced on).
  Otherwise a file you replace is gone for good.
- **Unfinished downloads:** Telegarr keeps what it has and goes on from there, also when you try again.
  Cancel or dismiss a video to delete its unfinished part.
- **Download hours:** set them under **Settings > Downloads**. Play on a waiting video makes an exception.
- **Free space:** downloads stop when less than 20 GB would be left. You can change that under
  **Settings > Downloads**.

[Back to the README](../README.md)
