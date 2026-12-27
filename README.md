# <img src="telegarr/static/logo.svg" alt="" width="40" height="40" align="absmiddle"> Telegarr

<picture>
<source media="(prefers-color-scheme: light)" srcset="docs/banner-light.gif">
<img src="docs/banner-dark.gif" alt="Telegarr: videos in a box marked Telegram download one at a time, then follow an arrow to Radarr or Sonarr">
</picture>

**Found a movie or episode on Telegram? Forward it to your own private channel.** Telegarr downloads it, works out
what it is, and imports it into Radarr or Sonarr.

**New here?** Start with [install and first setup](docs/INSTALL.md). You need a Radarr or Sonarr, a private
channel, and a folder they can all reach.

**You do the finding.** Telegarr only takes what **you** forward to **one private channel you created**. It doesn't
search Telegram, index channels, or read your other chats. Use it for videos you have the right to download.

[![Tests](https://github.com/SeZMehK/Telegarr/actions/workflows/test.yml/badge.svg)](https://github.com/SeZMehK/Telegarr/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/SeZMehK/Telegarr?color=008f65)](https://github.com/SeZMehK/Telegarr/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Proxmox LXC](https://img.shields.io/badge/Proxmox-LXC-E57000?logo=proxmox&logoColor=white)](docs/INSTALL.md#proxmox)
[![Debian 12 and 13](https://img.shields.io/badge/Debian-12_%7C_13-A81D33?logo=debian&logoColor=white)](docs/INSTALL.md#any-debian-12-or-13-machine)

![A tour of Telegarr: Activity, Needs attention, adding a movie, History, and the two themes](docs/tour.gif)

**[How it works](#how-it-works)** · **[Install](#install-in-one-line)** · **[First setup](docs/INSTALL.md#first-setup)** · **[Using it](docs/USING.md)** · **[Alerts](docs/ALERTS.md)** · **[Commands](docs/USING.md#commands)** · **[Security](SECURITY.md)** · **[Releases](https://github.com/SeZMehK/Telegarr/releases)**

> [!WARNING]
> **Telegarr signs in with your own Telegram account.** Its sign-in is stored on the machine you install it on, so
> anyone who gets into that machine could get into your Telegram. Read [SECURITY.md](SECURITY.md) first, and keep
> the web UI on your home network.
>
> It's also still an early version, so expect a few rough edges.

## How it works

<picture>
<source media="(prefers-color-scheme: light)" srcset="docs/workflow-light.png">
<img src="docs/workflow-dark.png" alt="1. You find a video on Telegram and forward it. 2. It arrives in your private channel. 3. Telegarr checks your libraries before downloading. If it's clear what it is and there's no file for it yet, it goes on. If it isn't in your library, is already there, or isn't clear, you decide. 4. It downloads, one video at a time. 5. Radarr or Sonarr puts it in your library.">
</picture>

When it needs you, the video waits under **Attention** in the web UI, and you can get an [alert](docs/ALERTS.md).
[More about matching](docs/USING.md#how-it-matches)

## What's new

See the [latest release](https://github.com/SeZMehK/Telegarr/releases/latest), or the [changelog](CHANGELOG.md) for everything before it.

## Install in one line

**Proxmox VE**, in the host's shell. It creates a small Debian container. Change the two paths to your media share
([all options](#container-options)):

```bash
MOUNT_HOST=/mnt/media MOUNT_CT=/mnt/media bash -c "$(wget -qO- https://raw.githubusercontent.com/SeZMehK/Telegarr/main/proxmox/create-lxc.sh)"
```

**Debian 12 or 13**, as root:

```bash
apt install -y git && git clone https://github.com/SeZMehK/Telegarr.git /opt/telegarr/src && bash /opt/telegarr/src/install.sh
```

Then run `telegarr password` (on Proxmox: `pct exec <ID> -- telegarr password`), and open the address it shows. [First setup](docs/INSTALL.md#first-setup) takes it from here.

| Platform | Install |
|---|---|
| **Proxmox VE** | The first line above ([options](#container-options), [steps](docs/INSTALL.md#proxmox)) |
| **Debian 12 or 13** | The second line above ([steps](docs/INSTALL.md#any-debian-12-or-13-machine)) |
| **Phone** | Nothing to install: open the web UI and use **Add to Home screen** |

### Container options

Put any of these in front of the Proxmox line, like the two paths:

| Option | Default | What it's for |
|---|---|---|
| `MOUNT_HOST` | **Required** | Your media share, as mounted on the Proxmox host |
| `MOUNT_CT` | **Required** | Where the container sees that share. Use the same path as in your Radarr and Sonarr containers |
| `CTID` | Next free ID | The container's ID |
| `CT_NAME` | `telegarr` | The container's name |
| `CORES` | `1` | Processor cores |
| `MEMORY` | `512` | RAM in MB |
| `DISK` | `8` | Disk size in GB. Videos go to your share, not here |
| `STORAGE` | `local-lvm` | Proxmox storage for the container's disk |
| `TEMPLATE_STORAGE` | `local` | Proxmox storage for the Debian template |
| `BRIDGE` | `vmbr0` | Network bridge |
| `IP` | `dhcp` | An address from your router, or a fixed one with its prefix, such as `192.0.2.10/24` |
| `GATEWAY` | None | Your router's address. Required with a fixed `IP` |
| `SHARE_GID` | None | If only a certain group can write to your share: that group's ID, as seen inside the container |
| `REPO` | `SeZMehK/Telegarr` | Where to install from, if you use your own fork |

For example, with your own ID, more memory and a fixed address:

```bash
CTID=120 MEMORY=1024 IP=192.0.2.10/24 GATEWAY=192.0.2.1 MOUNT_HOST=/mnt/media MOUNT_CT=/mnt/media bash -c "$(wget -qO- https://raw.githubusercontent.com/SeZMehK/Telegarr/main/proxmox/create-lxc.sh)"
```

The container runs Debian 13, is unprivileged with nesting on, has 512 MB of swap, and starts at boot. You can change
its size and network later in Proxmox, under **Resources** and **Network**. The web UI is on port 8990.

## A quick look

| Needs attention | Adding a title | History |
|---|---|---|
| [![A movie that isn't in Radarr yet, and one that is there already, with both copies compared](docs/attention.png)](docs/attention.png) | [![Adding a movie with a preset, or by choosing a folder](docs/add.png)](docs/add.png) | [![Imported, cancelled and dismissed videos, with a button to download one again](docs/history.png)](docs/history.png) |

| Reactor, the dark theme | Wellspring, the light theme |
|---|---|
| [![Activity in the dark theme: one movie downloading and three videos waiting](docs/activity.png)](docs/activity.png) | [![The same page in the light theme](docs/wellspring.png)](docs/wellspring.png) |

## Why Telegarr?

If you know Radarr and Sonarr, you know your way around:

| In Radarr / Sonarr | In Telegarr |
|---|---|
| Indexers and searching | You find a video on Telegram and forward it |
| Download client | Built in, with a queue, pause and resume, and download hours. A lost connection or a restart doesn't start over |
| Matching a release | Reads the file name, forgives small spelling differences, and handles anime without a season |
| Several copies of an app | Works with all of your Radarrs and Sonarrs, and finds the one that has the title |
| Upgrades | **Never replaces a file by itself.** You see both copies side by side, and decide |
| Manual import | **Attention**: everything that needs you, on one page |
| Connect | Alerts in [Discord or Home Assistant](docs/ALERTS.md) |
| Events and log files | The same, under **System** |
| Updates | `update` in the container. If a new version doesn't work there, the one you had comes back |

## What can I use it for?

| I want to… | Where |
|---|---|
| Get a movie or episode into my library from my phone | Forward it to your channel |
| Add a movie or show I don't have yet | **Attention**, with folder, quality profile and tags, or one tap through a preset |
| Sort out a whole season at once | **Attention**. One answer covers the group, and Telegarr remembers the name |
| Wait for an episode that's too new to be listed | Nothing to do. Telegarr looks again every 6 hours |
| Download something again | **History** |
| Only download at night | **Settings > Downloads** |
| Keep an eye on free space | **Settings > Downloads**. Downloads stop when less than 20 GB would be left |
| Move to another machine | **Settings > General**: backup and restore. You only sign in to Telegram again |

## Help and documentation

| Need | Read |
|---|---|
| Installing, first setup, updating and removing | [Install](docs/INSTALL.md) |
| What each page and button does, commands, tips | [Using Telegarr](docs/USING.md) |
| Discord and Home Assistant | [Alerts](docs/ALERTS.md) |
| What's stored, and how to keep it safe | [Security](SECURITY.md) |
| Something's wrong, or missing | [Open an issue](https://github.com/SeZMehK/Telegarr/issues). Never post your `config.json` or a `.session` file |

## Contribute

Bug reports and ideas are welcome, above all wrong matches: include the exact file name.
[CONTRIBUTING.md](CONTRIBUTING.md) says how to run the tests.

## Credits

Built on [Telethon](https://codeberg.org/Lonami/Telethon) and [aiohttp](https://github.com/aio-libs/aiohttp). The
bundled fonts, Chakra Petch and IBM Plex Sans, are under the SIL Open Font License. Telegarr isn't affiliated with
Telegram, Radarr or Sonarr.

Released under the [MIT license](LICENSE).
