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

## What you see in the channel

Each video gets one reply that updates as it goes:

| Message | Meaning |
|---|---|
| `Queued` | Telegarr has it. Videos download one at a time. |
| `Downloading 40% of 2.10 GB` | Updated about once a minute. |
| `Waiting for the storage` | Your share isn't mounted. It continues when the share is back. |
| `Imported: Title (2024)` | Radarr or Sonarr moved it into your library. |
| `Needs attention` | It says why, and the downloaded file is kept. |

If a movie or show wasn't in Radarr or Sonarr yet, add it and forward the video again. It imports
without downloading twice.

## How it matches

1. A file name with an episode number or air date goes to Sonarr. Everything else goes to Radarr.
2. If the app recognises the name, Telegarr imports exactly that match. The app's own rules still
   apply, so a file that isn't an upgrade is left alone.
3. If not, Telegarr looks for one clear close-spelling match in your library (85% alike, and the same
   year for movies). This never replaces an existing file.
4. Anything uncertain is left for Manual Import.

Videos without a file name use the first line of their caption.

## Before you start

- Radarr (v3 API) and/or Sonarr (v3 API), with the movies and shows already added
- A folder that both Telegarr and Radarr/Sonarr can read and write
- A **private channel** in Telegram, created by you, with no other admins. A group won't work.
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

Then run the setup with the ID it prints:

```sh
pct exec <ID> -- telegarr setup
```

## Install on any Debian 12 or 13 machine

```sh
apt install git
git clone https://github.com/SeZMehK/Telegarr.git /opt/telegarr/src
bash /opt/telegarr/src/install.sh
telegarr setup
```

Setup checks every answer as you go, then starts the service. Videos already in the channel before
the first start are ignored.

## Commands

| Command | What it does |
|---|---|
| `telegarr setup` | Change settings or sign in again |
| `telegarr status` | Version, state and the last log lines |
| `telegarr logs` | Follow the log |
| `update` or `telegarr update` | Install the latest version |
| `update --check` | Show the installed and latest version |
| `update v0.1.0` | Install a specific version, or roll back |

## Good to know

- **Folders:** give Telegarr its own folders, such as `Telegarr/Movies` and `Telegarr/TV`, not your
  library folders. Setup leaves a small `.telegarr-storage` file in each. That's how Telegarr knows
  the share is really mounted, so don't delete it.
- **Different paths:** if Radarr or Sonarr sees the same folder at another path, setup asks for it.
- **Protected channels:** Telegram doesn't allow forwarding from channels that restrict saving.
- **Free space:** downloads stop when less than 20 GB would be left. Change `min_free_gb` in
  `/var/lib/telegarr/config.json`, then run `systemctl restart telegarr`.

## Feedback

Please open an [issue](https://github.com/SeZMehK/Telegarr/issues). Never post your `config.json` or
a `.session` file.

Telegarr isn't affiliated with Telegram, Radarr or Sonarr. Released under the [MIT license](LICENSE).
