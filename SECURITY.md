# Security

Telegarr signs in as **your own Telegram account**. That login is stored in
`/var/lib/telegarr/telegram.session`, and anyone who gets that file can use your account. The same
folder holds your Radarr and Sonarr API keys in `config.json`. Both are readable only by the
`telegarr` user and root.

- Give Telegarr its own container or machine, and protect its backups: they contain the login.
- Turn on Two-Step Verification in Telegram.
- Keep the channel private, and don't add other admins. Any admin's posts would be downloaded.
- To cut off access, end the session in Telegram under **Settings > Devices**.

Telegarr opens no network ports. It talks only to Telegram and the Radarr and Sonarr addresses you
enter. Updates come from GitHub, and Python packages from PyPI, when you run `update`.

## Reporting a problem

Please don't open a public issue for a security problem. Use **Security > Report a vulnerability**
on GitHub.
