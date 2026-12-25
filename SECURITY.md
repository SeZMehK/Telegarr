# Security

Telegarr signs in as **your own Telegram account**. That login is stored in
`/var/lib/telegarr/telegram.session`, and anyone who gets that file can use your account. The same
folder holds your Radarr and Sonarr API keys in `config.json`. Both are readable only by the
`telegarr` user and root.

- Give Telegarr its own container or machine, and protect its backups: they contain the login.
- Turn on Two-Step Verification in Telegram.
- Keep the channel private, and don't add other admins. Any admin's posts would be downloaded.
- To cut off access, end the session in Telegram under **Settings > Devices**.

## The web UI

The web UI is off until you set a password with `telegarr password`. Then it listens on port 8990.

- **Don't open that port to the internet.** Use it at home, or through a VPN. It uses plain HTTP, so
  put it behind a reverse proxy with HTTPS if others share your network.
- Only a salted hash of the password is stored. After 10 wrong tries, an address has to wait 15 minutes.
- API keys and webhook addresses are never sent to the browser, and a saved key is never sent to a new address.
  The one exception is a settings backup: it holds all of them, so it asks for the password again. Keep that
  file private.
- They are also left out of the log files. File names, folders and local addresses aren't.
- Changing the password signs out every browser.
- Signing in to Telegram in the web UI uses a QR code, so no login code is typed into it. A Two-Step
  Verification password is only asked for in the terminal, by `telegarr signin`.

## Network

Telegarr opens no other ports. It talks only to Telegram, and to the Radarr, Sonarr and alert addresses you
enter. For titles that aren't in your library yet, it fetches posters from TMDB and TheTVDB. Your browser
only talks to Telegarr. It contacts GitHub when you press **Check for updates** or run `update`, which also gets Python
packages from PyPI.

## Reporting a problem

Please don't open a public issue for a security problem. Use **Security > Report a vulnerability**
on GitHub.
