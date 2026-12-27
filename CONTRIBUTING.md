# Contributing

Bug reports and ideas are welcome. Wrong matches are especially useful: include the exact file name.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest
```

Tests use a fake Telegram and a fake Radarr/Sonarr, so no account is needed. For a change users will
notice, raise `VERSION` and add a section to `CHANGELOG.md`. Merging a new `VERSION` to `main`
creates the release.

`requirements.txt` holds the exact version and fingerprint of every package, so an altered one is refused. Don't edit
it by hand. Change `requirements.in`, then rebuild both files with Python 3.11:

```sh
pip-compile --generate-hashes --strip-extras --allow-unsafe --no-emit-index-url requirements.in
pip-compile --generate-hashes --strip-extras --allow-unsafe --no-emit-index-url requirements-dev.in
```

GitHub checks the packages every week and suggests newer ones in a pull request. After merging one, raise `VERSION`
too, or nobody gets it: `update` only looks at the version number.

`tests/update.sh` installs Telegarr for real and tests a failing update. Only run it on a throwaway machine.

Never commit API keys, `config.json` or `.session` files.
