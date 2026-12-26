<img src="telegarr/static/logo.svg" width="72" alt="">

# Telegarr

**Forward a video to your private Telegram channel and Telegarr downloads it, sorts it, and imports
it into Radarr or Sonarr.**

```
Your phone ──forward──► your private channel ──► Telegarr ──► Radarr (movies)
                                                          └─► Sonarr (episodes)
```

Telegarr only takes what **you** forward to **one private channel you created**. It doesn't search
Telegram, index channels, or read your other chats. Use it for videos you have the right to download.

> **Early version.** It works through your own Telegram account, so read [SECURITY.md](SECURITY.md)
> before you install it.

![The Activity page: one movie downloading, three videos waiting, and what each one goes to](docs/activity.png)

## What it does

**Sorting and importing**

- Checks your library before downloading, so you never fetch a video twice by accident
- Matches names that are spelled a little differently, and anime names without a season
- Works with several Radarrs and Sonarrs, and finds the one that has the title
- Never replaces a file by itself. You can, after seeing both copies side by side

**Titles you don't have yet**

- Add them to Radarr or Sonarr from your phone, with folder, quality profile and tags, or with one tap
  through a preset
- Handles a whole season with one answer, and remembers the names you sorted out
- Keeps looking for shows and episodes that are too new to be listed

**Downloads**

- Go on where they stopped after a lost connection or a restart
- Pause, resume, move to the top, or only start at certain hours

**Everything else**

- A web UI made for phones too, with posters, history, events and log files
- A dark theme (Midgar) and a light one (Lifestream), or follow your device
- Alerts in Discord or Home Assistant
- Backup and restore, and an `update` command

<p>
<img src="docs/attention.png" width="300" alt="Needs attention on a phone: a movie that isn't in Radarr yet, and one that is there already, with both copies compared">
<img src="docs/add.png" width="300" alt="Adding a movie on a phone, with a preset or by choosing a folder">
</p>

![The same Activity page in Lifestream, the light theme](docs/lifestream.png)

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

## Before you start

- Radarr (v3 API) and/or Sonarr (v3 API). You can use several of each
- A folder that both Telegarr and Radarr/Sonarr can read and write
- A **private channel** in Telegram, created by you, with no other admins. Telegarr can make one for you.
  A group won't work.
- Your own `api_id` and `api_hash` from [my.telegram.org](https://my.telegram.org), under
  **API development tools**

## Install on Proxmox

In the Proxmox host shell. Change the paths to match your share:

```sh
wget https://raw.githubusercontent.com/SeZMehK/Telegarr/main/proxmox/create-lxc.sh
MOUNT_HOST=/mnt/media MOUNT_CT=/mnt/media bash create-lxc.sh
```

This creates an unprivileged Debian 13 container (1 core, 512 MB RAM, 8 GB disk). The other options
are listed at the top of the script. If only a certain group can write to your share, set
`SHARE_GID` to that group's ID as seen inside the container.

The container's console in Proxmox opens without a login and shows Telegarr's address.
[SECURITY.md](SECURITY.md) says how to change that.

Then choose a username and password for the web UI, with the ID it prints:

```sh
pct exec <ID> -- telegarr password
```

Open the address it shows, and finish under **Settings**: **Telegram** (scan a QR code with your phone and
pick a channel) and **Apps** (add your Radarr and Sonarr). To do it all in the terminal, run `telegarr setup` instead.

## Install on any Debian 12 or 13 machine

```sh
apt install git
git clone https://github.com/SeZMehK/Telegarr.git /opt/telegarr/src
bash /opt/telegarr/src/install.sh
telegarr password        # or: telegarr setup
```

Videos already in the channel before the first start are ignored.

## Web UI

Turn it on, or change its username or password, with:

```sh
telegarr password
```

Then open `http://<address>:8990`. On a phone, use **Add to Home screen**. Keep it on your own network:
see [SECURITY.md](SECURITY.md). To use another port, set `web_port` in `/var/lib/telegarr/config.json`,
then run `systemctl restart telegarr`.

| Page | What's there |
|---|---|
| **Activity** | What's downloading, and the queue. Pause, cancel, or move a video to the top |
| **Attention** | Videos that need a decision from you |
| **History** | What you imported, cancelled or dismissed, with a search box and totals. Download any of it again: on a phone, tap the row first |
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

## Alerts

Telegarr posts as you, so Telegram doesn't alert you to its messages. Under **Settings > Connect** it can
send alerts to:

- **Discord:** paste a webhook address from **Server Settings > Integrations > Webhooks**.
  You can set the name and avatar here, or leave them empty to use the webhook's own.
- **Home Assistant:** paste `http://<home assistant>:8123/api/webhook/<your-id>`, and add an automation
  that uses the same ID. Change the notify action to your phone's:

```yaml
alias: Telegarr alert
triggers:
  - trigger: webhook
    webhook_id: your-id        # make it long and hard to guess
    allowed_methods: [POST]
    local_only: true
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "{{ trigger.json.title }}"
      message: "{{ trigger.json.video }} {{ trigger.json.message }}"
      data:
        url: "{{ trigger.json.link }}"
        clickAction: "{{ trigger.json.link }}"
```

Home Assistant says yes to any webhook ID, so a passed test only counts once your phone buzzes.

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
For more detail, set the log level to Debug under **Settings > General**. Keys, passwords and webhook
addresses are left out, but file names, folders and local addresses aren't, so look before you share one.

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

## Feedback

Please open an [issue](https://github.com/SeZMehK/Telegarr/issues). Never post your `config.json` or
a `.session` file.

Telegarr isn't affiliated with Telegram, Radarr or Sonarr. Released under the [MIT license](LICENSE). The bundled
fonts, Chakra Petch and IBM Plex Sans, are under the SIL Open Font License.
