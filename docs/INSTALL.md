# Install and first setup

## Before you start

- Radarr (v3 API) and/or Sonarr (v3 API). You can use several of each
- A folder that both Telegarr and Radarr/Sonarr can read and write
- A **private channel** in Telegram, created by you, with no other admins. Telegarr can make one for you.
  A group won't work.
- Your own `api_id` and `api_hash` from Telegram. They're free, and [the steps are below](#get-your-api_id-and-api_hash)

## Proxmox

In the Proxmox host shell. Change the two paths to match your media share:

```bash
MOUNT_HOST=/mnt/media MOUNT_CT=/mnt/media bash -c "$(wget -qO- https://raw.githubusercontent.com/SeZMehK/Telegarr/main/proxmox/create-lxc.sh)"
```

- `MOUNT_HOST` is the share as mounted on the Proxmox host
- `MOUNT_CT` is where the container sees it. Using the same path as your Radarr and Sonarr containers is easiest

This creates an unprivileged Debian 13 container (by default 1 core, 512 MB RAM, 8 GB disk). It doesn't change any
other guest. The [container options](../README.md#container-options) list everything you can set, such as the ID,
size, storage and a fixed IP address. You can also [read the script](../proxmox/create-lxc.sh) first.

Then choose a username and password for the web UI, with the ID it prints:

```bash
pct exec <ID> -- telegarr password
```

The container's console in Proxmox opens without a login and shows Telegarr's address.
[SECURITY.md](../SECURITY.md) says how to change that.

## Any Debian 12 or 13 machine

As root:

```bash
apt install git
git clone https://github.com/SeZMehK/Telegarr.git /opt/telegarr/src
bash /opt/telegarr/src/install.sh
telegarr password
```

## Get your api_id and api_hash

They let your own copy of Telegarr connect to Telegram. You only do this once.

1. Open [my.telegram.org/apps](https://my.telegram.org/apps) and enter your phone number with the country code.
2. Type in the code you get. It comes as a message in your Telegram app, not as a text message.
3. If you see a menu, choose **API development tools**.
4. For **App title** and **Short name**, enter the same simple word: 5 to 32 letters, without spaces. Leave the
   URL empty, and pick any platform.
5. Press **Create application**. Keep the page open: you need **App api_id** and **App api_hash** in the next part.

**Does it only say ERROR?** Telegram's form often doesn't say what's wrong. Try another word, turn off your VPN, or
use a private window or another device.

Keep the code and the `api_hash` to yourself, like a password. Each phone number gets one `api_id`, so if you
already have one, the page shows it, and you can use it here too.

## First setup

1. **Sign in.** Open the address it shows, such as `http://192.0.2.10:8990`. On a phone, use **Add to Home screen**.
2. **Telegram.** Under **Settings > Telegram**, enter your `api_id` and `api_hash` ([how to get them](#get-your-api_id-and-api_hash)), scan the QR code with your
   phone, and pick your channel or let Telegarr make one.
3. **Apps.** Under **Settings > Apps**, add your Radarr and Sonarr. Their API key is under
   **Settings > General** in each. Give Telegarr its own download folder, not one of your library folders.
4. **Try it.** Forward a video to your channel, and watch it under **Activity**.

Videos already in the channel before the first start are ignored. To do it all in the terminal, run
`telegarr setup` instead.

Keep the web UI on your own network: see [SECURITY.md](../SECURITY.md). To use another port, set `web_port` in
`/var/lib/telegarr/config.json`, then run `systemctl restart telegarr`.

## Updating

```bash
update
```

Run it in the container. `update --check` only looks, and `update v0.13.0` installs a certain version.

After installing, it watches the new version for a moment. If that doesn't keep running, or the web UI doesn't come
back, the version you had is put back by itself, and `update` shows why. You can read it again under **System > Log files >
Updates**. Your settings and downloads aren't touched. This only works if Telegarr was running before the update.

## If Telegarr can't write to your share

The container is unprivileged, so it may not have the rights your other machines have. In the container, see which
group owns the folder:

```bash
ls -ln /mnt/media
```

The fourth column is the group's ID. If that group can write there, let Telegarr join it. For ID 1000:

```bash
SHARE_GID=1000 bash /opt/telegarr/src/install.sh
```

If the ID is 65534, the container can't use that group. Change the rights on the share or its mount on the Proxmox
host instead.

## Removing Telegarr

First end its session in Telegram, under **Settings > Devices**. Then delete the container, or on a Debian machine, as
root:

```bash
systemctl disable --now telegarr
[ "$(readlink /usr/bin/update)" != /usr/bin/telegarr-update ] || rm /usr/bin/update
rm -rf /opt/telegarr /var/lib/telegarr /etc/telegarr
rm -f /usr/bin/telegarr /usr/bin/telegarr-update /etc/systemd/system/telegarr.service
systemctl daemon-reload
userdel telegarr
```

Your library and download folders stay as they are.

[Back to the README](../README.md)
