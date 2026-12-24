# Contributing

Bug reports and ideas are welcome. Wrong matches are especially useful: include the exact file name.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest pyflakes
.venv/bin/python -m pytest
```

Tests use a fake Telegram and a fake Radarr/Sonarr, so no account is needed. For a change users will
notice, raise `VERSION` and add a section to `CHANGELOG.md`. Merging a new `VERSION` to `main`
creates the release.

Never commit API keys, `config.json` or `.session` files.
